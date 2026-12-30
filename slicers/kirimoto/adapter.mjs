import {join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {setEnvironmentData} from 'node:worker_threads'
import {CACHE, bundle, limitThreads, normalize} from '../_common.mjs'

const app = bundle({
  name: 'kirimoto', version: '4.7.4',
  files: ['lib/pack/kiri-eng.js', 'lib/pack/kiri-work.js', 'lib/pack/kiri-pool.js', 'wasm/kiri-geo.wasm', 'wasm/manifold.wasm'],
  local: join(CACHE, 'kiri-release'),
})
export const detect = app.detect

const PATTERNS = {rectilinear: 'linear', line: 'linear', triangles: 'triangle', honeycomb: 'hex'}

function settings(profile) {
  const p = normalize(profile)
  return {
    device: {
      bedWidth: p.bed_x, bedDepth: p.bed_y, maxHeight: p.bed_z, originCenter: false,
      extruders: [{extFilament: p.filament_diameter, extNozzle: p.nozzle_diameter, extOffsetX: 0, extOffsetY: 0}],
      gcodePre: ['G21', 'G90', 'M82', 'G28', 'G92 E0'], gcodePost: ['M84'],
    },
    process: {
      sliceHeight: p.layer_height, firstSliceHeight: p.first_layer_height, sliceShells: p.walls, sliceLineWidth: p.line_width,
      sliceTopLayers: p.top_layers, sliceBottomLayers: p.bottom_layers,
      sliceFillSparse: p.infill_density / 100, sliceFillType: PATTERNS[p.infill_pattern] ?? p.infill_pattern,
      outputFeedrate: p.inner_wall_speed, outputFinishrate: p.outer_wall_speed, outputSeekrate: p.travel_speed,
      outputBrimCount: Math.round(p.brim_width / p.line_width), outputRaft: false, firstLayerBrim: p.brim_width,
      outputFillMult: 1, outputShellMult: 1, outputSparseMult: 1, firstLayerPrintMult: 1,
      sliceSupportType: p.supports ? 'automatic' : 'disabled',
      sliceSupportAngle: 50, sliceSupportDensity: 0.15, sliceSupportOffset: 0.35, sliceSupportGap: 1,
    },
  }
}

function drawing() {
  return new Proxy(() => {}, {
    get: (target, key) => key === 'width' || key === 'height' ? 2 : key === Symbol.toPrimitive ? () => 0 : drawing(),
    set: () => true, apply: () => drawing(),
  })
}

export async function init({workDir, threads, profile}) {
  const {dir, version, bundle_bytes} = app.describe(workDir)
  const base = pathToFileURL(join(dir, 'lib/pack/'))
  const count = limitThreads(threads)
  setEnvironmentData('kirimoto-threads', count)
  setEnvironmentData('kirimoto-base', base.href)
  await import('./worker.mjs')
  globalThis.window = globalThis
  globalThis.document = new EventTarget()
  document.createElement = drawing
  globalThis.addEventListener = () => {}
  globalThis.removeEventListener = () => {}
  const {Engine} = await import(new URL('kiri-eng.js', base))
  const engine = new Engine({workURL: new URL('kiri-work.js', base).href, poolURL: new URL('kiri-pool.js', base).href})
  function configure(values) {
    const {device, process} = settings(values)
    engine.setMode('FDM').setController({threaded: count > 3, healMesh: true}).setDevice(device).setProcess(process).setRender(false)
  }
  configure(profile)
  while (globalThis.kiri_api.work.isBusy()) await new Promise(done => setTimeout(done, 5))
  return {
    threads: count > 3 ? 1 + Math.max(4, Math.round(count * 0.75)) : 1, bundle_bytes, version,
    async slice(stl, values) {
      if (count < 4 && (values ?? profile)?.supports) throw Error('Kiri:Moto supports need at least 4 threads')
      configure(values ?? profile)
      if (engine.widget.mesh) {
        engine.widget = new engine.widget.constructor()
        engine.settings.widget = {[engine.widget.id]: {}}
      }
      await engine.parse(stl.buffer.slice(stl.byteOffset, stl.byteOffset + stl.byteLength))
      engine.setTopOffset(0)
      await engine.slice()
      await engine.prepare()
      return {gcode: await engine.export()}
    },
  }
}
