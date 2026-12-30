import {readFileSync} from 'node:fs'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {setEnvironmentData} from 'node:worker_threads'
import {CACHE, bundle, limitThreads, normalize, orcaSettings, placement} from '../_common.mjs'

const app = bundle({name: 'orca_wasm', version: '2.4.2-patch29', files: ['slicer-mt.js', 'slicer-mt.wasm'], local: join(CACHE, 'hiosdra')})
export const detect = app.detect

export async function init({workDir, threads}) {
  const {dir, version, bundle_bytes} = app.describe(workDir)
  const count = limitThreads(threads)
  const script = fileURLToPath(new URL('worker.cjs', import.meta.url))
  setEnvironmentData('orca_wasm', {script: join(dir, 'slicer-mt.js'), threads: count})
  const {default: {OneSlicerEngine}} = await import('./worker.cjs')
  const engine = await OneSlicerEngine.createEngine({runtime: {
    mainScriptUrlOrBlob: script, locateFile: file => join(dir, file), wasmBinary: readFileSync(join(dir, 'slicer-mt.wasm')),
    print() {}, printErr() {},
  }})
  const session = await engine.createSession()
  return {
    threads: count, bundle_bytes, version,
    async slice(stl, profile) {
      const p = normalize(profile)
      await session.init(new TextEncoder().encode(JSON.stringify(orcaSettings(p))))
      const [x, y, z] = placement(stl, p)
      await session.setObjects(stl, {
        schemaVersion: '0.7.0',
        plates: [{id: 'plate', label: 'Plate 1', index: 0}],
        meshes: [{id: 'mesh', format: 'stl', dataRange: {offset: 0, length: stl.length}}],
        objects: [{id: 'object', meshId: 'mesh'}],
        instances: [{id: 'instance', objectId: 'object', plateId: 'plate', transform: {matrix: [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1]}}],
        modifierVolumes: [],
      })
      const result = await session.slice({
        schemaVersion: '0.7.0', plateSelection: 'selected', plateIds: ['plate'], includeGcode: true, includeStatistics: false,
      })
      const asset = result.plateResults[0].assets.find(item => item.kind === 'gcode')
      const gcode = await session.getAsset(asset.id)
      if (!gcode.length || gcode.length !== asset.byteLength) throw Error('incomplete G-code')
      return {gcode, wasmPeakBytes: engine.binding.module.HEAPU8.buffer.byteLength}
    },
  }
}
