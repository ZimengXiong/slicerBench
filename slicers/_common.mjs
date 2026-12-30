import {createHash} from 'node:crypto'
import {existsSync, readFileSync, statSync} from 'node:fs'
import os from 'node:os'
import {join, resolve} from 'node:path'
import {fileURLToPath} from 'node:url'

export const CACHE = '/mnt/4TB/scratch/wasm-bench-bear3/slicers'
const CONFIGS = fileURLToPath(new URL('../configs/', import.meta.url))
const SUPPORT_ANGLE = 40
const BEAD = 1 - Math.PI / 4
const PROFILE = {
  bed_x: 350, bed_y: 350, bed_z: 350, nozzle_diameter: 0.4, filament_diameter: 1.75, layer_height: 0.2,
  first_layer_height: 0.2, line_width: 0.45, walls: 2, top_layers: 4, bottom_layers: 4, infill_density: 15,
  infill_pattern: 'grid', supports: false, support_on_build_plate_only: false, brim_width: 0, skirt_loops: 0,
  wall_generator: 'arachne', outer_wall_speed: 120, inner_wall_speed: 200, infill_speed: 200, travel_speed: 350,
  default_accel: 5000,
}

const readConfig = name => JSON.parse(readFileSync(join(CONFIGS, name), 'utf8'))
export const sha256 = path => createHash('sha256').update(readFileSync(path)).digest('hex')
const round = value => Number(value.toFixed(4))

export function normalize(profile) {
  const p = {...PROFILE, ...profile}
  p.infill_density = parseFloat(p.infill_density)
  return p
}

export function bundle({name, version, files, local, builds}) {
  function locate(workDir) {
    const variable = `SLICERBENCH_${name.toUpperCase()}_DIR`
    const places = process.env[variable]
      ? [[variable, resolve(process.env[variable])]]
      : [['installed', resolve(workDir ?? 'work', 'slicers', name)], ['local cache', local]]
    for (const [source, dir] of places) {
      if (files.every(file => existsSync(join(dir, file)))) return {source, dir}
    }
    throw Error(`${name} not found, run install.py`)
  }
  function describe(workDir) {
    const {source, dir} = locate(workDir)
    const digest = builds && sha256(join(dir, files[0]))
    return {
      dir, source,
      version: builds ? builds[digest] ?? 'local-' + digest.slice(0, 8) : version,
      bundle_bytes: files.reduce((total, file) => total + statSync(join(dir, file)).size, 0),
    }
  }
  async function detect(workDir) {
    try {
      const {version, bundle_bytes, source} = describe(workDir)
      return {available: true, version, bundle_bytes, detail: source}
    } catch (error) {
      return {available: false, version: '', bundle_bytes: 0, detail: error.message}
    }
  }
  return {describe, detect}
}

export function limitThreads(threads) {
  const count = Math.max(1, Math.floor(threads || os.availableParallelism()))
  const cpus = os.cpus()
  os.cpus = () => Array.from({length: count}, (_, i) => cpus[i % cpus.length])
  globalThis.navigator ??= {}
  Object.defineProperty(navigator, 'hardwareConcurrency', {value: count, configurable: true})
  return count
}

export function bounds(stl) {
  const view = new DataView(stl.buffer, stl.byteOffset, stl.byteLength)
  const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity]
  for (let face = 96; face < stl.byteLength; face += 50) {
    for (let i = 0; i < 9; i++) {
      const value = view.getFloat32(face + i * 4, true), axis = i % 3
      if (value < low[axis]) low[axis] = value
      if (value > high[axis]) high[axis] = value
    }
  }
  return {low, high}
}

export function placement(stl, p) {
  const {low, high} = bounds(stl)
  return [p.bed_x / 2 - (low[0] + high[0]) / 2, p.bed_y / 2 - (low[1] + high[1]) / 2, -low[2]]
}

export function orcaSettings(profile, bambu = false) {
  const p = normalize(profile)
  const width = String(p.line_width), layer = String(p.layer_height), accel = String(p.default_accel)
  const outer = String(Math.min(3000, p.default_accel))
  const settings = {
    ...readConfig('machine.json'), ...readConfig('filament.json'),
    ...readConfig(bambu ? 'process-bambu.json' : 'process.json'),
    printable_area: ['0x0', `${p.bed_x}x0`, `${p.bed_x}x${p.bed_y}`, `0x${p.bed_y}`],
    printable_height: String(p.bed_z),
    nozzle_diameter: [String(p.nozzle_diameter)],
    filament_diameter: [String(p.filament_diameter)],
    layer_height: layer,
    initial_layer_print_height: String(p.first_layer_height),
    wall_loops: String(p.walls),
    wall_generator: p.wall_generator,
    top_shell_layers: String(p.top_layers),
    bottom_shell_layers: String(p.bottom_layers),
    sparse_infill_density: p.infill_density + '%',
    sparse_infill_pattern: bambu && p.infill_pattern === 'rectilinear' ? 'zig-zag' : p.infill_pattern,
    brim_type: p.brim_width ? 'outer_only' : 'no_brim',
    brim_width: String(p.brim_width),
    skirt_loops: String(p.skirt_loops),
    outer_wall_speed: String(p.outer_wall_speed),
    inner_wall_speed: String(p.inner_wall_speed),
    sparse_infill_speed: String(p.infill_speed),
    internal_solid_infill_speed: String(p.infill_speed),
    travel_speed: String(p.travel_speed),
    default_acceleration: accel,
    inner_wall_acceleration: accel,
    outer_wall_acceleration: outer,
    enable_support: '0',
  }
  for (const key of ['line_width', 'outer_wall_line_width', 'inner_wall_line_width', 'sparse_infill_line_width',
    'internal_solid_infill_line_width', 'top_surface_line_width', 'support_line_width']) settings[key] = width
  if (p.wall_generator === 'classic' && !bambu) settings.gap_fill_target = 'everywhere'
  if (p.supports) {
    Object.assign(settings, {
      enable_support: '1', support_type: 'normal(auto)', support_style: 'default',
      support_threshold_angle: String(SUPPORT_ANGLE),
      support_on_build_plate_only: String(Number(p.support_on_build_plate_only)),
      support_top_z_distance: layer, support_bottom_z_distance: layer,
    })
  }
  for (const key of ['type', 'name', 'from', 'instantiation', 'compatible_printers']) delete settings[key]
  return settings
}

export function curaSettings(profile) {
  const p = normalize(profile)
  const line = round(p.line_width - p.layer_height * BEAD)
  const walls = round(line * p.walls)
  const offset = round(-p.layer_height * BEAD / 2)
  const pattern = {rectilinear: 'zigzag', line: 'lines', 'tri-hexagon': 'trihexagon', stars: 'trihexagon'}[p.infill_pattern] ?? p.infill_pattern
  const spacing = {grid: 2, triangles: 3, trihexagon: 3, cubic: 3, cubicsubdiv: 3, gyroid: 0.96}[pattern] ?? 1
  const outer = Math.min(3000, p.default_accel)
  const settings = {
    ...readConfig('cura.json'),
    machine_width: p.bed_x, machine_depth: p.bed_y, machine_height: p.bed_z, z_seam_x: p.bed_x / 2,
    machine_nozzle_size: p.nozzle_diameter, material_diameter: p.filament_diameter,
    layer_height: p.layer_height, layer_height_0: p.first_layer_height, infill_sparse_thickness: p.layer_height,
    line_width: line, wall_line_width: line, wall_line_width_0: line, wall_line_width_x: line,
    skin_line_width: line, roofing_line_width: line, infill_line_width: line,
    wall_line_count: p.walls, wall_thickness: walls,
    top_layers: p.top_layers, bottom_layers: p.bottom_layers, initial_bottom_layers: p.bottom_layers,
    top_skin_expand_distance: walls, bottom_skin_expand_distance: walls,
    xy_offset: offset, xy_offset_layer_0: offset,
    bridge_skin_material_flow: round(100 * Math.PI * 0.2 ** 2 / line / p.layer_height),
    bridge_skin_density: round(100 * line / p.line_width),
    infill_sparse_density: p.infill_density, infill_pattern: pattern,
    infill_line_distance: p.infill_density ? round(100 * p.line_width / p.infill_density * spacing) : 0,
    speed_wall_0: p.outer_wall_speed, speed_wall_x: p.inner_wall_speed,
    speed_infill: p.infill_speed, speed_topbottom: p.infill_speed,
    speed_travel: p.travel_speed, speed_travel_layer_0: p.travel_speed,
    acceleration_wall_0: outer, acceleration_wall_x: p.default_accel, acceleration_infill: p.default_accel,
    acceleration_topbottom: p.default_accel, acceleration_roofing: p.default_accel,
    adhesion_type: p.brim_width ? 'brim' : p.skirt_loops ? 'skirt' : 'none',
    brim_width: p.brim_width, brim_line_count: Math.round(p.brim_width / p.line_width), skirt_line_count: p.skirt_loops,
    support_enable: Boolean(p.supports),
  }
  if (p.supports) {
    const gap = round(p.line_width / 0.15)
    Object.assign(settings, {
      support_structure: 'normal', support_angle: 90 - SUPPORT_ANGLE,
      support_type: p.support_on_build_plate_only ? 'buildplate' : 'everywhere',
      support_pattern: 'zigzag', support_infill_rate: 15,
      support_line_distance: gap, support_initial_layer_line_distance: gap,
      support_infill_sparse_thickness: p.layer_height, support_xy_distance: 0.35, support_xy_distance_overhang: 0.35,
      support_z_distance: p.layer_height, support_top_distance: p.layer_height, support_bottom_distance: p.layer_height,
      support_interface_enable: false, support_roof_enable: false, support_bottom_enable: false,
      support_brim_enable: false, support_use_towers: false, support_offset: 0,
      support_line_width: line, support_interface_line_width: line, support_roof_line_width: line,
      speed_support: p.infill_speed, speed_support_infill: p.infill_speed,
      acceleration_support: p.default_accel, acceleration_support_infill: p.default_accel,
    })
    for (const key of ['support', 'support_infill', 'support_interface', 'support_roof', 'support_bottom']) settings[key + '_extruder_nr'] = 0
    settings.support_extruder_nr_layer_0 = 0
  }
  return settings
}
