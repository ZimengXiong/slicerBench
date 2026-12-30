import {createHash} from 'node:crypto'
import fs from 'node:fs'
import {createServer} from 'node:http'
import {createRequire, syncBuiltinESMExports} from 'node:module'
import os from 'node:os'
import path from 'node:path'
import {fileURLToPath, pathToFileURL} from 'node:url'
import {parseArgs} from 'node:util'
import workers from 'node:worker_threads'

const HOST = fileURLToPath(import.meta.url)
const CHANNEL = 'slicerbench-probe'
const THREADS = 'slicerbench-threads'
const require = createRequire(import.meta.url)

function instrument(scope, inWorker, changed) {
  const wasm = scope.WebAssembly
  const refs = new Set()
  const known = new WeakSet()
  const own = new WeakSet()
  const probe = {peak: 0, now: 0}
  const shared = memory => typeof scope.SharedArrayBuffer === 'function' && memory.buffer instanceof scope.SharedArrayBuffer
  probe.sample = () => {
    let total = 0
    for (const ref of refs) {
      const memory = ref.deref()
      if (memory) total += memory.buffer.byteLength
      else refs.delete(ref)
    }
    probe.now = total
    if (total > probe.peak) probe.peak = total
    changed(total)
    return total
  }
  const observe = memory => {
    if (inWorker && shared(memory) && !own.has(memory)) return
    if (!known.has(memory)) {
      known.add(memory)
      refs.add(new WeakRef(memory))
    }
    probe.sample()
  }
  const Memory = wasm.Memory
  const grow = Memory.prototype.grow
  Memory.prototype.grow = function (...args) {
    const result = grow.apply(this, args)
    observe(this)
    return result
  }
  wasm.Memory = new Proxy(Memory, {
    construct(target, args, self) {
      const memory = Reflect.construct(target, args, self)
      own.add(memory)
      observe(memory)
      return memory
    },
  })
  const track = result => {
    const instance = result?.instance ?? result
    if (instance instanceof wasm.Instance) {
      for (const value of Object.values(instance.exports)) if (value instanceof Memory) observe(value)
    }
    return result
  }
  wasm.Instance = new Proxy(wasm.Instance, {
    construct(target, args, self) {
      return track(Reflect.construct(target, args, self))
    },
  })
  for (const name of ['instantiate', 'instantiateStreaming']) {
    const original = wasm[name]
    if (original) wasm[name] = async function (...args) {
      return track(await original.apply(this, args))
    }
  }
  return probe
}

async function drive(load, context, input, options, probe, changed) {
  const clock = () => performance.now()
  const slice = async handle => {
    const stl = input.slice()
    const start = clock()
    const result = await handle.slice(stl, context.profile)
    const value = result?.gcode ?? result
    const bytes = typeof value === 'string' ? new TextEncoder().encode(value) : value instanceof ArrayBuffer ? new Uint8Array(value) : value
    const time = clock() - start
    if (!ArrayBuffer.isView(bytes) || !bytes.byteLength) throw Error('adapter returned no G-code')
    probe.sample()
    probe.reported = Math.max(probe.reported, result?.wasmPeakBytes ?? 0)
    return {time, bytes}
  }
  probe.reported = 0
  const start = clock()
  const adapter = await load()
  if (typeof adapter.init !== 'function') throw Error('adapter exports no init')
  const handle = await adapter.init(context)
  if (typeof handle?.slice !== 'function') throw Error('adapter init returned no slice function')
  const init = clock() - start
  probe.sample()
  const first = await slice(handle)
  const hashes = [await changed(first.bytes)]
  for (let i = 0; i < options.warmups; i++) await slice(handle)
  const times = []
  let last = first
  for (let i = 0; i < options.repeats; i++) {
    last = await slice(handle)
    times.push(last.time)
    hashes.push(await changed(last.bytes))
  }
  const sorted = [...times].sort((a, b) => a - b)
  const middle = sorted.length >> 1
  const result = {
    cold_init_ms: init,
    cold_slice_ms: first.time,
    warm_slice_ms: sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2,
    warm_runs_ms: times,
    time_to_preview_ms: init + first.time,
    determinism_repeat_match: new Set(hashes).size === 1,
    threads_reported: handle.threads ?? null,
    version: handle.version ?? null,
  }
  return {result, bytes: last.bytes}
}

function normalize(bytes) {
  const text = Buffer.from(bytes.buffer, bytes.byteOffset, bytes.byteLength).toString('latin1')
  const hash = createHash('sha256')
  for (const line of text.split('\n')) {
    const code = line.split(';', 1)[0].trim()
    if (code) hash.update(code + '\n', 'latin1')
  }
  return hash.digest('hex')
}

const message = error => String(error?.stack ?? error?.message ?? error).slice(0, 1200)

function limitThreads(count) {
  if (!count) return
  Object.defineProperty(navigator, 'hardwareConcurrency', {value: count, configurable: true})
  const cpus = os.cpus
  os.cpus = () => cpus().slice(0, count)
  os.availableParallelism = () => count
}

function watchWorkers(started, stopped) {
  workers.Worker = new Proxy(workers.Worker, {
    construct(target, [file, options = {}], self) {
      const execArgv = [...(options.execArgv ?? process.execArgv), '--import', import.meta.url]
      const worker = Reflect.construct(target, [file, {...options, execArgv}], self)
      started()
      worker.once('exit', stopped)
      return worker
    },
  })
}

function insideWorker() {
  limitThreads(workers.getEnvironmentData(THREADS))
  const channel = new workers.BroadcastChannel(CHANNEL)
  channel.unref()
  const id = workers.threadId
  instrument(globalThis, true, bytes => channel.postMessage({id, bytes}))
  watchWorkers(() => channel.postMessage({id, workers: 1}), () => channel.postMessage({id, workers: -1}))
  syncBuiltinESMExports()
}

function memoryPeak() {
  let peak = process.resourceUsage().maxRSS * 1024
  try {
    const value = /VmHWM:\s+(\d+)/.exec(fs.readFileSync('/proc/self/status', 'utf8'))
    if (value) peak = Number(value[1]) * 1024
  } catch {}
  return Math.max(peak, process.memoryUsage.rss())
}

function rendererPeak() {
  if (process.platform !== 'linux') return null
  const parents = new Map()
  const peaks = new Map()
  for (const pid of fs.readdirSync('/proc').filter(name => /^\d+$/.test(name))) {
    try {
      const status = fs.readFileSync(`/proc/${pid}/status`, 'utf8')
      parents.set(Number(pid), Number(/PPid:\s+(\d+)/.exec(status)[1]))
      if (fs.readFileSync(`/proc/${pid}/cmdline`, 'latin1').includes('--type=renderer')) {
        peaks.set(Number(pid), Number(/VmHWM:\s+(\d+)/.exec(status)[1]) * 1024)
      }
    } catch {}
  }
  let best = 0
  for (const [pid, bytes] of peaks) {
    let parent = pid
    while (parent > 1 && parent !== process.pid) parent = parents.get(parent) ?? 0
    if (parent === process.pid) best = Math.max(best, bytes)
  }
  return best || null
}

function contextFor(args, profile) {
  const work = path.resolve(args['work-dir'])
  return {
    workDir: work,
    workUrl: pathToFileURL(work + path.sep).href,
    threads: Number(args.threads) || 1,
    profile,
    browser: false,
    environment: 'node',
  }
}

async function detect(adapter, context) {
  const module = await import(pathToFileURL(adapter))
  if (typeof module.detect !== 'function') throw Error('adapter exports no detect')
  const found = await module.detect(context.workDir)
  return {
    available: Boolean(found?.available),
    version: String(found?.version ?? ''),
    bundle_bytes: Number(found?.bundle_bytes ?? 0),
    detail: String(found?.detail ?? ''),
  }
}

async function benchNode(adapter, context, input, options) {
  const remote = new Map()
  let remotePeak = 0
  let live = 0
  let most = 0
  let probe = {now: 0}
  const total = () => {
    remotePeak = Math.max(remotePeak, probe.now + [...remote.values()].reduce((sum, bytes) => sum + bytes, 0))
  }
  const count = change => {
    live += change
    most = Math.max(most, live)
  }
  const channel = new workers.BroadcastChannel(CHANNEL)
  channel.onmessage = ({data}) => {
    if (data.workers) return count(data.workers)
    remote.set(data.id, data.bytes)
    total()
  }
  channel.unref()
  probe = instrument(globalThis, false, () => total())
  workers.setEnvironmentData(THREADS, options.threads)
  watchWorkers(() => count(1), () => count(-1))
  limitThreads(options.threads)
  syncBuiltinESMExports()
  const {result, bytes} = await drive(() => import(pathToFileURL(adapter)), context, input, options, probe, normalize)
  await new Promise(resolve => setTimeout(resolve, 20))
  total()
  return {
    bytes,
    result: {
      ...result,
      runtime: 'node',
      runtime_version: process.version,
      peak_rss_bytes: memoryPeak(),
      rss_source: 'node',
      wasm_peak_bytes: Math.max(remotePeak, probe.peak, probe.reported) || null,
      threads_observed: most + 1,
    },
  }
}

async function browserMain(start) {
  let live = 0
  let most = 0
  const Original = globalThis.Worker
  if (Original) globalThis.Worker = new Proxy(Original, {
    construct(target, args, self) {
      const worker = Reflect.construct(target, args, self)
      const end = worker.terminate
      live++
      most = Math.max(most, live)
      worker.terminate = function () {
        live--
        worker.terminate = end
        return end.call(this)
      }
      return worker
    },
  })
  Object.defineProperty(navigator, 'hardwareConcurrency', {value: start.options.threads, configurable: true})
  const probe = instrument(globalThis, false, () => {})
  const hash = async bytes => (await fetch('/hash', {method: 'POST', body: bytes.slice()})).text()
  try {
    const input = new Uint8Array(await (await fetch('/model')).arrayBuffer())
    const {result, bytes} = await drive(() => import(start.adapter), start.context, input, start.options, probe, hash)
    await fetch('/output', {method: 'POST', body: bytes.slice()})
    postMessage({result: {...result, wasm_peak_bytes: Math.max(probe.peak, probe.reported) || null, threads_observed: most + 1}})
  } catch (error) {
    postMessage({error: String(error?.stack ?? error).slice(0, 1200)})
  }
}

const TYPES = {
  '.js': 'text/javascript', '.mjs': 'text/javascript', '.cjs': 'text/javascript', '.wasm': 'application/wasm',
  '.json': 'application/json', '.html': 'text/html', '.css': 'text/css',
}

async function findPlaywright(work) {
  const places = [process.env.SLICERBENCH_PLAYWRIGHT, path.join(work, 'node_modules'), path.join(process.cwd(), 'node_modules')]
  for (const name of ['playwright', 'playwright-core']) {
    for (const place of places) {
      if (!place) continue
      try {
        return require(path.join(path.resolve(place), name))
      } catch {}
    }
    try {
      return require(name)
    } catch {}
  }
  throw Error('Playwright is not installed')
}

async function benchBrowser(adapter, context, input, options) {
  const {chromium} = await findPlaywright(context.workDir)
  const roots = {repo: path.dirname(path.dirname(path.dirname(adapter))), work: context.workDir}
  const start = {
    adapter: '/repo/' + path.relative(roots.repo, adapter).split(path.sep).map(encodeURIComponent).join('/'),
    options,
  }
  const page = `<!doctype html><meta charset="utf-8"><title>slicerbench</title>`
  let output
  const server = createServer(async (request, response) => {
    const send = (status, type, body) => {
      response.writeHead(status, {
        'content-type': type, 'cache-control': 'no-store', 'cross-origin-opener-policy': 'same-origin',
        'cross-origin-embedder-policy': 'require-corp', 'cross-origin-resource-policy': 'same-origin',
      })
      response.end(body)
    }
    try {
      const url = new URL(request.url, 'http://localhost')
      if (request.method === 'POST') {
        const chunks = []
        for await (const chunk of request) chunks.push(chunk)
        const body = Buffer.concat(chunks)
        if (url.pathname === '/hash') return send(200, 'text/plain', normalize(body))
        if (url.pathname === '/output') {
          output = body
          return send(200, 'text/plain', '')
        }
        return send(404, 'text/plain', '')
      }
      if (url.pathname === '/') return send(200, 'text/html', page)
      if (url.pathname === '/model') return send(200, 'application/octet-stream', input)
      if (url.pathname === '/worker.mjs') {
        const code = [instrument, drive, browserMain].map(String).join('\n')
        return send(200, 'text/javascript', `${code}\nbrowserMain(${JSON.stringify(start)})`)
      }
      const [, name, ...rest] = decodeURIComponent(url.pathname).split('/')
      const root = roots[name]
      const file = root && path.resolve(root, rest.join('/'))
      if (!file || !file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return send(404, 'text/plain', '')
      return send(200, TYPES[path.extname(file)] ?? 'application/octet-stream', fs.readFileSync(file))
    } catch (error) {
      send(500, 'text/plain', message(error))
    }
  })
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve))
  const origin = `http://127.0.0.1:${server.address().port}`
  start.context = {...context, workDir: '/work', workUrl: `${origin}/work/`, browser: true, environment: 'browser'}
  let browser
  try {
    browser = await chromium.launch({headless: true})
    const tab = await browser.newPage()
    await tab.goto(origin)
    const answer = await tab.evaluate(() => new Promise(resolve => {
      const worker = new Worker('/worker.mjs', {type: 'module'})
      worker.onmessage = event => resolve(event.data)
      worker.onerror = event => resolve({error: event.message || 'worker failed to start'})
    }))
    if (answer.error) throw Error(answer.error)
    if (!output) throw Error('browser sent no G-code')
    const rss = rendererPeak()
    return {bytes: output, result: {...answer.result, runtime: 'browser', runtime_version: `Chromium ${browser.version()}`, peak_rss_bytes: rss, rss_source: rss ? 'renderer' : null}}
  } finally {
    await browser?.close()
    server.close()
  }
}

async function bench(adapter, args, context) {
  const input = new Uint8Array(fs.readFileSync(args.model))
  const options = {
    threads: context.threads,
    warmups: Math.max(0, Number(args.warmups)),
    repeats: Math.max(1, Number(args.repeats)),
  }
  let done
  let fallback = null
  if (args.browser) {
    try {
      done = await benchBrowser(adapter, context, input, options)
    } catch (error) {
      fallback = message(error)
      console.error('browser run failed, using Node:', fallback)
    }
  }
  done ??= await benchNode(adapter, context, input, options)
  fs.writeFileSync(args.output, done.bytes)
  const found = await detect(adapter, context)
  return {
    status: 'ok',
    error: null,
    ...done.result,
    version: done.result.version ?? found.version,
    bundle_bytes: found.bundle_bytes,
    gcode_bytes: done.bytes.byteLength,
    gcode_sha256: createHash('sha256').update(done.bytes).digest('hex'),
    fallback_reason: fallback,
  }
}

async function main() {
  const {values: args, positionals: [action, file]} = parseArgs({
    allowPositionals: true,
    options: {
      'work-dir': {type: 'string'}, model: {type: 'string'}, output: {type: 'string'}, profile: {type: 'string'},
      threads: {type: 'string', default: '1'}, warmups: {type: 'string', default: '1'},
      repeats: {type: 'string', default: '3'}, browser: {type: 'boolean', default: false},
    },
  })
  const write = value => fs.writeSync(1, JSON.stringify(value) + '\n')
  const fail = error => {
    write(action === 'detect'
      ? {available: false, version: '', bundle_bytes: 0, detail: message(error)}
      : {status: 'error', error: message(error)})
    process.exit(action === 'detect' ? 0 : 1)
  }
  process.on('uncaughtException', fail)
  process.on('unhandledRejection', fail)
  process.stdout.write = process.stderr.write.bind(process.stderr)
  try {
    if (!['detect', 'bench'].includes(action) || !file || !args['work-dir']) {
      throw Error('usage: wasm_host.mjs detect|bench <adapter.mjs> --work-dir <dir>')
    }
    const adapter = path.resolve(file)
    if (action === 'detect') write(await detect(adapter, contextFor(args, null)))
    else {
      for (const name of ['model', 'output', 'profile']) {
        if (!args[name]) throw Error(`--${name} is required`)
        args[name] = path.resolve(args[name])
      }
      const profile = JSON.parse(fs.readFileSync(args.profile, 'utf8'))
      write(await bench(adapter, args, contextFor(args, profile)))
    }
    process.exit(0)
  } catch (error) {
    fail(error)
  }
}

if (!workers.isMainThread) insideWorker()
else if (process.argv[1] && fs.realpathSync(process.argv[1]) === fs.realpathSync(HOST)) await main()
