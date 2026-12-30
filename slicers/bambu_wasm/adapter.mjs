import {readFileSync} from 'node:fs'
import {join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {crc32} from 'node:zlib'
import {CACHE, bundle, limitThreads, normalize, orcaSettings, placement} from '../_common.mjs'

const app = bundle({
  name: 'bambu_wasm', version: '0.2.0',
  files: ['bambu-engine-core.mjs', 'engine-mt.mjs', 'engine-mt.wasm'], local: join(CACHE, 'gantry'),
})
export const detect = app.detect

const TYPES = `<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/><Default Extension="config" ContentType="text/xml"/></Types>`
const RELATIONS = `<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>`
const PLATE = `<?xml version="1.0" encoding="UTF-8"?>
<config><object id="2"><metadata key="name" value="Part"/><metadata key="extruder" value="1"/><part id="1" subtype="normal_part"><metadata key="name" value="Part"/><metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/></part></object><plate><metadata key="plater_id" value="1"/><metadata key="plater_name" value=""/><metadata key="locked" value="false"/><model_instance><metadata key="object_id" value="2"/><metadata key="instance_id" value="0"/></model_instance></plate></config>`

function mesh(stl, offset) {
  const view = new DataView(stl.buffer, stl.byteOffset, stl.byteLength)
  const ids = new Map(), vertices = [], triangles = []
  function vertex(at) {
    const x = view.getFloat32(at, true), y = view.getFloat32(at + 4, true), z = view.getFloat32(at + 8, true)
    const key = `${x},${y},${z}`
    let id = ids.get(key)
    if (id === undefined) {
      id = vertices.push(`<vertex x="${x}" y="${y}" z="${z}"/>`) - 1
      ids.set(key, id)
    }
    return id
  }
  for (let at = 96; at < stl.byteLength; at += 50) triangles.push(`<triangle v1="${vertex(at)}" v2="${vertex(at + 12)}" v3="${vertex(at + 24)}"/>`)
  return `<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"><metadata name="Application">BambuStudio-02.00.02.01</metadata><metadata name="BambuStudio:3mfVersion">1</metadata><resources><object id="1" type="model"><mesh><vertices>${vertices.join('')}</vertices><triangles>${triangles.join('')}</triangles></mesh></object><object id="2" name="Part" type="model"><components><component objectid="1" transform="1 0 0 0 1 0 0 0 1 0 0 0"/></components></object></resources><build><item objectid="2" transform="1 0 0 0 1 0 0 0 1 ${offset.join(' ')}" printable="1"/></build></model>`
}

function zip(files) {
  const parts = [], directory = []
  let offset = 0
  for (const [name, text] of Object.entries(files)) {
    const title = Buffer.from(name), data = Buffer.from(text), fields = Buffer.alloc(26)
    fields.writeUInt16LE(20, 0)
    fields.writeUInt16LE(0x21, 8)
    fields.writeUInt32LE(crc32(data), 10)
    fields.writeUInt32LE(data.length, 14)
    fields.writeUInt32LE(data.length, 18)
    fields.writeUInt16LE(title.length, 22)
    const position = Buffer.alloc(14)
    position.writeUInt32LE(offset, 10)
    parts.push(Buffer.from('PK\x03\x04'), fields, title, data)
    directory.push(Buffer.from('PK\x01\x02\x14\x00'), fields, position, title)
    offset += 30 + title.length + data.length
  }
  const count = Object.keys(files).length, index = Buffer.concat(directory), end = Buffer.alloc(18)
  end.writeUInt16LE(count, 4)
  end.writeUInt16LE(count, 6)
  end.writeUInt32LE(index.length, 8)
  end.writeUInt32LE(offset, 12)
  return Buffer.concat([...parts, index, Buffer.from('PK\x05\x06'), end])
}

export async function init({workDir, threads}) {
  const {dir, version, bundle_bytes} = app.describe(workDir)
  const count = limitThreads(threads)
  const {runSlice} = await import(pathToFileURL(join(dir, 'bambu-engine-core.mjs')))
  const {default: factory} = await import(pathToFileURL(join(dir, 'engine-mt.mjs')))
  const wasmModule = await WebAssembly.compile(readFileSync(join(dir, 'engine-mt.wasm')))
  return {
    threads: count, bundle_bytes, version,
    async slice(stl, profile) {
      const p = normalize(profile)
      const settings = {...orcaSettings(p, true), from: 'project', name: 'project_settings', version: '02.08.02.61'}
      const input = zip({
        '[Content_Types].xml': TYPES, '_rels/.rels': RELATIONS, 'Metadata/model_settings.config': PLATE,
        'Metadata/project_settings.config': JSON.stringify(settings), '3D/3dmodel.model': mesh(stl, placement(stl, p)),
      })
      const {plates, result, log} = await runSlice(factory, {wasmModule, input, plate: 1, presets: 'project'})
      if (!plates[0]) throw Error(`${result.error_string || 'no plate'} ${log.slice(-3).join(' ')}`)
      return {gcode: plates[0].gcode, wasmPeakBytes: result.heap_bytes}
    },
  }
}
