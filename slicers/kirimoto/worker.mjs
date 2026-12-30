import fs from 'node:fs'
import {readFile} from 'node:fs/promises'
import {runInThisContext} from 'node:vm'
import {Worker as Thread, getEnvironmentData, parentPort, workerData} from 'node:worker_threads'

const job = workerData?.kirimoto
const threads = getEnvironmentData('kirimoto-threads')
if (job) Object.defineProperty(navigator, 'hardwareConcurrency', {value: threads, configurable: true})
const wasmFile = name => new URL('../../wasm/' + name, getEnvironmentData('kirimoto-base'))
const read = fs.readFile
fs.readFile = (path, ...rest) => {
  const wasm = typeof path === 'string' && path.match(/^\.\.[\\/]wasm[\\/](.+)$/)
  return read(wasm ? wasmFile(wasm[1]) : path, ...rest)
}
globalThis.self = globalThis
globalThis.location = new URL(job?.href ?? getEnvironmentData('kirimoto-base'))
globalThis.fetch = async url => {
  const target = new URL(url, location)
  if (target.protocol !== 'file:') throw Error('nonlocal request: ' + url)
  const wasm = target.pathname.match(/\/wasm\/([^/]+)$/)
  const file = wasm ? wasmFile(wasm[1]) : target
  const headers = file.pathname.endsWith('.wasm') ? {'content-type': 'application/wasm'} : {}
  return new Response(await readFile(file), {headers})
}
globalThis.Worker = class {
  constructor(url, options = {}) {
    const href = new URL(url, location).href
    this.thread = new Thread(new URL(import.meta.url), {workerData: {kirimoto: {href, name: options.name, classic: options.type !== 'module'}}})
    this.thread.on('message', data => this.onmessage?.({data, target: this}))
    this.thread.on('error', error => { throw error })
  }
  postMessage(...args) { this.thread.postMessage(...args) }
  terminate() { return this.thread.terminate() }
}
if (job) {
  globalThis.name = job.name
  globalThis.postMessage = (...args) => parentPort.postMessage(...args)
  globalThis.WorkerGlobalScope = Object
  if (job.classic) {
    process.type = 'renderer'
    runInThisContext(await readFile(location, 'utf8'), {filename: location.pathname})
  } else {
    await import(location.href)
  }
  parentPort.on('message', data => self.onmessage({data}))
}
