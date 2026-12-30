import {join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {CACHE, bundle, limitThreads, normalize} from '../_common.mjs'

const app = bundle({
  name: 'pancakewasm',
  files: ['panasm.wasm', 'single.wasm', 'runtime/pool.mjs', 'runtime/worker.mjs'],
  local: CACHE,
  builds: {
    '5d2854fd30e3dbe95c3a81403be6578e49b578ce0a1ec368a1248acbf2fc8f51': '2.4',
    '25e989ef25d4a5b2a5de35d692c43b7fca4111f80f71cb19847f9407d180100b': '2.3',
    'cc1ecadb2df578ffcb2345c270315590be16524303b47ca17d0c41d569187824': '2.2',
  },
})
export const detect = app.detect

function options(profile) {
  const p = normalize(profile)
  const words = Object.entries({
    'layer-height': p.layer_height, 'first-layer-height': p.first_layer_height, 'line-width': p.line_width,
    walls: p.walls, 'top-layers': p.top_layers, 'bottom-layers': p.bottom_layers,
    infill: p.infill_density, 'infill-pattern': p.infill_pattern,
    'bed-x': p.bed_x, 'bed-y': p.bed_y, 'bed-z': p.bed_z,
    speed: p.inner_wall_speed, 'outer-wall-speed': p.outer_wall_speed, 'travel-speed': p.travel_speed,
    'brim-width': p.brim_width, 'skirt-loops': p.skirt_loops,
  }).flatMap(([key, value]) => ['--' + key, String(value)])
  if (p.supports) words.push('--supports')
  if (p.supports && p.support_on_build_plate_only) words.push('--support-on-build-plate-only')
  return words
}

export async function init({workDir, threads}) {
  const {dir, version, bundle_bytes} = app.describe(workDir)
  const {pool} = await import(pathToFileURL(join(dir, 'runtime/pool.mjs')))
  const engine = await pool(limitThreads(threads))
  return {
    threads: engine.count, bundle_bytes, version,
    async slice(stl, profile) {
      const result = await engine.slice(stl, options(profile))
      return {gcode: result.output, wasmPeakBytes: result.peak * 1048576, usedBytes: result.used * 1048576}
    },
  }
}
