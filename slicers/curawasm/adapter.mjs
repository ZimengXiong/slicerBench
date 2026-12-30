import {readFileSync} from 'node:fs'
import {join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {CACHE, bundle, curaSettings} from '../_common.mjs'

const app = bundle({name: 'curawasm', version: '1.5.2', files: ['cura.cjs', 'cura-defs.json'], local: CACHE})
export const detect = app.detect

export async function init({workDir}) {
  const {dir, version, bundle_bytes} = app.describe(workDir)
  const {default: factory} = await import(pathToFileURL(join(dir, 'cura.cjs')))
  const {fdmprinter, fdmextruder} = JSON.parse(readFileSync(join(dir, 'cura-defs.json'), 'utf8'))
  const definitions = {
    fdmprinter, fdmextruder,
    printer: {name: 'printer', version: 2, inherits: 'fdmprinter', metadata: {machine_extruder_trains: {0: 'extruder'}}, overrides: {}},
    extruder: {name: 'extruder', version: 2, inherits: 'fdmextruder', metadata: {machine: 'printer', position: '0'}, overrides: {}},
  }
  globalThis['cura-wasm-progress-callback'] = () => {}
  globalThis['cura-wasm-metadata-callback'] = () => {}
  let compiled, messages = []
  const instantiateWasm = (imports, done) => {
    const instance = new WebAssembly.Instance(compiled, imports)
    done(instance, compiled)
    return instance.exports
  }
  async function create() {
    const engine = await factory({
      noInitialRun: true, print() {}, printErr: line => messages.push(String(line)),
      ...(compiled ? {instantiateWasm} : {}),
    })
    engine.FS.mkdir('/definitions')
    for (const [name, value] of Object.entries(definitions)) engine.FS.writeFile(`/definitions/${name}.def.json`, JSON.stringify(value))
    return engine
  }
  const instantiate = WebAssembly.instantiate
  WebAssembly.instantiate = async (...args) => {
    const result = await instantiate(...args)
    compiled = result.module ?? compiled
    return result
  }
  let ready
  try {
    ready = await create()
  } finally {
    WebAssembly.instantiate = instantiate
  }
  return {
    threads: 1, bundle_bytes, version,
    async slice(stl, profile) {
      messages = []
      const engine = ready ?? await create()
      ready = null
      const settings = Object.entries(curaSettings(profile)).flatMap(([key, value]) => ['-s', `${key}=${value}`])
      engine.FS.writeFile('model.stl', stl)
      try {
        engine.callMain(['slice', '-j', 'definitions/printer.def.json', '-o', 'model.gcode', ...settings, '-e0', ...settings, '-l', 'model.stl'])
        return {gcode: engine.FS.readFile('model.gcode'), wasmPeakBytes: engine.HEAPU8.buffer.byteLength}
      } catch (error) {
        throw Error(`${error} ${messages.slice(-5).join(' | ')}`)
      }
    },
  }
}
