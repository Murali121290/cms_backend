/**
 * File Manager Configuration
 *
 * Drives the enterprise file manager for the publishing workflow.
 */

// ── ChapterFile ────────────────────────────────────────────────────────────

export interface ChapterFileMetadata {
  dpi?:              number
  width?:            number
  height?:           number
  colorProfile?:     string
  xmlType?:          string
  validationStatus?: 'valid' | 'invalid' | 'pending'
  packageStatus?:    string
  reviewer?:         string
  reviewStatus?:     string
}

export type ProcessingStatus = 'idle' | 'queued' | 'processing' | 'completed' | 'failed'

export interface ChapterFile {
  id:               string
  folder:           FolderKey
  fileName:         string
  extension:        string
  size:             string
  sizeBytes:        number
  uploadedBy:       string
  uploadedOn:       string
  path:             string
  metadata?:        ChapterFileMetadata
  processingStatus: ProcessingStatus
}

export type FolderKey =
  | 'manuscript' | 'art_input' | 'art' | 'converted' | 'indesign' | 'proof' | 'xml' | 'misc' | 'backup'
  | 'common_art' | 'pdf' | 'font' | 'library' | 'template' | 'print_preset'
  | 'cover_input' | 'images'
  | 'stylesheet_template'
  | 'template_indesign' | 'template_common_art' | 'template_font' | 'template_library'

export type ColumnKey =
  | 'fileName' | 'fileType' | 'size' | 'uploadedBy' | 'uploadedOn'
  | 'pageCount'
  | 'dimensions' | 'dpi' | 'colorProfile'
  | 'packageStatus'
  | 'reviewer' | 'reviewStatus'
  | 'xmlType' | 'validationStatus'

export interface ColumnDefinition { key: ColumnKey; header: string; width: number }

export const COLUMN_DEFINITIONS: Record<ColumnKey, ColumnDefinition> = {
  fileName:        { key: 'fileName',        header: 'File Name',      width: 240 },
  fileType:        { key: 'fileType',        header: 'Type',           width:  70 },
  pageCount:       { key: 'pageCount',       header: 'Pages',          width:  70 },
  size:            { key: 'size',            header: 'Size',           width:  80 },
  uploadedBy:      { key: 'uploadedBy',      header: 'Uploaded By',    width: 130 },
  uploadedOn:      { key: 'uploadedOn',      header: 'Uploaded On',    width: 140 },
  dimensions:      { key: 'dimensions',      header: 'Dimensions',     width: 100 },
  dpi:             { key: 'dpi',             header: 'DPI',            width:  60 },
  colorProfile:    { key: 'colorProfile',    header: 'Color Profile',  width: 110 },
  packageStatus:   { key: 'packageStatus',   header: 'Package Status', width: 120 },
  reviewer:        { key: 'reviewer',        header: 'Reviewer',       width: 120 },
  reviewStatus:    { key: 'reviewStatus',    header: 'Review Status',  width: 110 },
  xmlType:         { key: 'xmlType',         header: 'XML Type',       width: 100 },
  validationStatus:{ key: 'validationStatus',header: 'Validation',     width: 100 },
}

export interface FolderConfig {
  label: string
  icon: string
  allowUpload: boolean
  allowDownload: boolean
  columns: ColumnKey[]
  parent?: string
  /** Backend category when it differs from the label (Art track "Input" → "Art Input"). */
  category?: string
}

export const FOLDER_CONFIG: Record<string, FolderConfig> = {
  manuscript: { label:'Manuscript', icon:'FileText',      allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','pageCount','size','uploadedBy','uploadedOn'] },
  art:        { label:'Art',        icon:'Image',         allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','dimensions','dpi','colorProfile','size','uploadedBy','uploadedOn'] },
  // Converted holds image files produced by the Image Editor's convert
  // action (e.g. PNG/JPG rendered from an EPS source). Uploads are disabled
  // — the folder is populated only by the conversion pipeline, so a user
  // dropping a file here would create something with no clear source.
  converted:  { label:'Converted',  icon:'Image',         allowUpload:false, allowDownload:true,  columns:['fileName','fileType','dimensions','dpi','colorProfile','size','uploadedBy','uploadedOn'] },
  indesign:   { label:'InDesign',   icon:'Layers',        allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','packageStatus','size','uploadedBy','uploadedOn'] },
  proof:      { label:'Proof',      icon:'ClipboardCheck',allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','reviewer','reviewStatus','size','uploadedBy','uploadedOn'] },
  xml:        { label:'XML',        icon:'Code2',         allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','xmlType','validationStatus','size','uploadedBy','uploadedOn'] },
  misc:       { label:'Final delivery', icon:'FolderOpen',    allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
  backup:     { label:'Backup',     icon:'Archive',       allowUpload:false, allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
}

export const DESIGN_FOLDER_CONFIG: Record<string, FolderConfig> = {
  indesign:     { label:'InDesign',   icon:'Layers',        allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','packageStatus','size','uploadedBy','uploadedOn'] },
  converted:    FOLDER_CONFIG.converted,
  pdf:          { label:'Pdf',        icon:'FileText',      allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
  template:     { label:'template',   icon:'Layout',        allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
  template_indesign:   { label:'InDesign',   icon:'Layout',  allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'], parent: 'template' },
  template_common_art: { label:'Common Art', icon:'Image',   allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'], parent: 'template' },
  template_font:       { label:'Font',       icon:'Type',    allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'], parent: 'template' },
  template_library:    { label:'Library',    icon:'FolderArchive', allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'], parent: 'template' },
  print_preset: { label:'Print Preset',icon:'Printer',     allowUpload:true,  allowDownload:true,  columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
  misc:         FOLDER_CONFIG.misc,
}

// Cover chapter (Cover track, like Design): uploads/<client>/<project>/Cover/<folder> (app/services/cover_track.py)
export const COVER_FOLDER_CONFIG: Record<string, FolderConfig> = {
  cover_input: { label:'Input',    icon:'FolderOpen', allowUpload:true, allowDownload:true, category:'Input', columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
  indesign:    { label:'InDesign', icon:'Layers',     allowUpload:true, allowDownload:true, columns:['fileName','fileType','packageStatus','size','uploadedBy','uploadedOn'] },
  images:      { label:'Images',   icon:'Image',      allowUpload:true, allowDownload:true, columns:['fileName','fileType','dimensions','dpi','colorProfile','size','uploadedBy','uploadedOn'] },
  font:        { label:'Font',     icon:'Type',       allowUpload:true, allowDownload:true, columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
  pdf:         { label:'Pdf',      icon:'FileText',   allowUpload:true, allowDownload:true, columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
  misc:        FOLDER_CONFIG.misc,
}

export const CE_SUPPORT_FOLDER_CONFIG: Record<string, FolderConfig> = {
  stylesheet_template: { label:'Style sheet template', icon:'FileCode', allowUpload:true, allowDownload:true, columns:['fileName','fileType','size','uploadedBy','uploadedOn'] },
}

// Art track "Input": the art the PM uploads from Manuscript Analysis. Kept as the
// originals; the art team copies into Art with "Copy to Art". Only the PM, a
// Manager or an Admin can change it (the backend enforces this too).
export const ART_INPUT_FOLDER: FolderConfig = {
  label: 'Input', icon: 'FolderOpen', allowUpload: true, allowDownload: true, category: 'Art Input',
  columns: ['fileName','fileType','dimensions','dpi','colorProfile','size','uploadedBy','uploadedOn'],
}

export const ART_FOLDER_CONFIG: Record<string, FolderConfig> = {
  art_input:  ART_INPUT_FOLDER,
  art:        FOLDER_CONFIG.art,
  converted:  FOLDER_CONFIG.converted,
  misc:       FOLDER_CONFIG.misc,
  backup:     FOLDER_CONFIG.backup,
}

export const MANUSCRIPT_FOLDER_CONFIG: Record<string, FolderConfig> = {
  manuscript: FOLDER_CONFIG.manuscript,
  xml:        FOLDER_CONFIG.xml,
  indesign:   FOLDER_CONFIG.indesign,
  proof:      FOLDER_CONFIG.proof,
  misc:       FOLDER_CONFIG.misc,
  backup:     FOLDER_CONFIG.backup,
}

export const INPUTS_FOLDER_CONFIG: Record<string, FolderConfig> = {
  manuscript: FOLDER_CONFIG.manuscript,
  art:        FOLDER_CONFIG.art,
  indesign:   FOLDER_CONFIG.indesign,
  misc:       FOLDER_CONFIG.misc,
}

export function getFolderConfigForChapter(chapterName: string): Record<string, FolderConfig> {
  const name = chapterName.toLowerCase()
  if (name === 'design') return DESIGN_FOLDER_CONFIG
  if (name === 'cover') return COVER_FOLDER_CONFIG
  if (name === 'ce support') return CE_SUPPORT_FOLDER_CONFIG
  if (name.startsWith('inputs')) return INPUTS_FOLDER_CONFIG
  if (name.includes('art')) return ART_FOLDER_CONFIG
  return MANUSCRIPT_FOLDER_CONFIG
}

export const PROCESSING_ACTIONS: Record<string, string[]> = {
  initiation:   ['Structure Tag','Metadata Check','File Integrity'],
  design:   ['Structure Tag'],
  editing:      ['Structure Tag','Run QA Report','Reference Check','Accessibility Validation','AI QC'],
  copyediting:  ['Technical Editor','Grammar Check','Style Consistency','Reference Validation'],
  production:   ['Generate EPUB','Validate XML','Generate PDF','Package InDesign'],
  qc:           ['QC Checklist','Validation Check','Missing Elements'],
  proofreading: ['Markup Review','Correction Tracking'],
}

export function getProcessingActions(stageName: string): string[] {
  const key = stageName.toLowerCase()
  if (PROCESSING_ACTIONS[key]) return PROCESSING_ACTIONS[key]
  const found = Object.entries(PROCESSING_ACTIONS).find(([k]) => key.includes(k) || k.includes(key))
  return found ? found[1] : []
}

// ── File Actions Menu — Processing item visibility ──────────────────────────
//
// Controls which "Processing" items in the per-file actions menu (⋮) are shown for a
// given chapter stage. Each key lists the exact `stage_name` value(s) (as seeded in
// stage_master / workflow_master, see seed.py) that action belongs to — matched
// case-insensitively but otherwise as a full, exact stage name (no partial/substring match).
// Use '*' for an action that should always be visible regardless of stage.
//
// To add a new processing action: add its key here with the stage(s) it belongs to, then
// reference that key via `isProcessingActionVisibleForStage(key, stageName)` when rendering
// the corresponding <DropdownMenu.Item> in ChapterFilePage.tsx — no other code changes needed.
export type ProcessingActionKey =
  | 'structuring' | 'structuringQa' | 'preEditingQa' | 'referenceValidation' | 'referenceReview'
  | 'languageEdit' | 'technicalEdit' | 'unifiedReview'
  | 'manuscriptAnalysis' | 'manuscriptAnalysisQa'
  | 'permissionsCheck' | 'aiCreditExtraction' | 'biasScan' | 'wordToXml' | 'wordToIndesign'
  | 'xmlToIndesign' | 'indesignToXml' | 'indesignToXhtml' | 'xhtmlToIndesign' | 'viewProof' | 'inddToProof' | 'styleValidation' | 'artValidation'

const PRODUCTION_STAGES = [
  'XML Conversion',
  'Typesetting',
  'Typesetting / Layout',
  'Typesetting (Revised)',
  'Non-XML Conversion',
  'Non-XML Processing',
  'Proofreading'
]

const WORD_TO_INDESIGN_STAGES = [
  ...PRODUCTION_STAGES,
  'Word 2 Indesign Converstion',
  'Word 2 Indesign Conversion'
]

export const PROCESSING_ACTION_STAGE_MAP: Record<ProcessingActionKey, string[] | '*'> = {
  structuring:          ['Pre-editing','Pre-editing QA'],
  structuringQa:        ['Pre-editing','Pre-editing QA'],
  preEditingQa:         ['Pre-editing','Pre-editing QA'],
  referenceValidation:  ['Pre-editing','Pre-editing QA'],
  referenceReview:      ['Pre-editing','Pre-editing QA'],
  styleValidation:      ['Pre-editing', 'Pre-editing QA', 'XML Conversion', 'Word 2 Indesign Converstion', 'Word 2 Indesign Conversion', 'Non-XML Processing', 'Non-XML Conversion', 'Manuscript Analysis'],
  artValidation:        ['Pre-editing', 'Pre-editing QA', 'XML Conversion', 'Word 2 Indesign Converstion', 'Word 2 Indesign Conversion', 'Non-XML Processing', 'Non-XML Conversion', 'Manuscript Analysis'],
  languageEdit:         ['Pre-editing', 'Copyediting', 'Language Editing', 'Language Editing QA'],
  technicalEdit:        ['Language Editing','Language Editing QA'],
  unifiedReview:        ['Pre-editing','Pre-editing QA','Language Editing','Language Editing QA'],
  manuscriptAnalysis:   ['Manuscript Analysis', 'Job Initiation', 'Manuscript Analysis / Job Initiation'],
  manuscriptAnalysisQa: ['Manuscript Analysis', 'Job Initiation', 'Manuscript Analysis / Job Initiation'],
  permissionsCheck:     ['Digital Processing'],
  aiCreditExtraction:   ['Digital Processing'],
  biasScan:             ['Digital Processing'],
  wordToXml:            PRODUCTION_STAGES,
  wordToIndesign:       WORD_TO_INDESIGN_STAGES,
  xmlToIndesign:        WORD_TO_INDESIGN_STAGES,
  indesignToXml:        WORD_TO_INDESIGN_STAGES,
  indesignToXhtml:      WORD_TO_INDESIGN_STAGES,
  xhtmlToIndesign:      WORD_TO_INDESIGN_STAGES,
  viewProof:            WORD_TO_INDESIGN_STAGES,
  inddToProof:          '*'
}

let _dynamicStageActionsMap: Record<string, string[]> | null = null

export function setDynamicStageActionsMap(map: Record<string, string[]>) {
  _dynamicStageActionsMap = map
}

export function getDynamicStageActionsMap(): Record<string, string[]> | null {
  return _dynamicStageActionsMap
}

export function isProcessingActionVisibleForStage(action: ProcessingActionKey, stageName: string): boolean {
  const key = stageName.trim().toLowerCase()
  // Check dynamically loaded mapping if available
  if (_dynamicStageActionsMap && Object.prototype.hasOwnProperty.call(_dynamicStageActionsMap, action)) {
    const list = _dynamicStageActionsMap[action]
    if (Array.isArray(list)) {
      return list.some(stage => stage.trim().toLowerCase() === key)
    }
  }
  // Fallback to static defaults
  const rule = PROCESSING_ACTION_STAGE_MAP[action]
  if (rule === '*') return true
  return rule ? rule.some(stage => stage.toLowerCase() === key) : false
}

export interface FileTypeIcon { icon: string; color: string }

export const FILE_TYPE_ICONS: Record<string, FileTypeIcon> = {
  doc:{ icon:'FileText',color:'#2B579A' }, docx:{ icon:'FileText',color:'#2B579A' },
  pdf:{ icon:'FileText',color:'#DC2626' }, txt:{ icon:'FileText',color:'#6B7280' },
  jpg:{ icon:'Image',color:'#D97706' },    jpeg:{ icon:'Image',color:'#D97706' },
  png:{ icon:'Image',color:'#059669' },    tif:{ icon:'Image',color:'#7C3AED' },
  tiff:{ icon:'Image',color:'#7C3AED' },   eps:{ icon:'Image',color:'#DB2777' },
  svg:{ icon:'Image',color:'#EA580C' },    bmp:{ icon:'Image',color:'#6B7280' },
  indd:{ icon:'Layers',color:'#FF3366' },  idml:{ icon:'Layers',color:'#FF3366' },  indt:{ icon:'Layers',color:'#FF3366' },
  xml:{ icon:'Code2',color:'#059669' },    zip:{ icon:'Archive',color:'#78716C' },
  epub:{ icon:'BookOpen',color:'#A855F7' },
  default:{ icon:'File',color:'#9CA3AF' },
}

export function fileTypeIcon(ext: string): FileTypeIcon {
  return FILE_TYPE_ICONS[ext.toLowerCase().replace(/^\./, '')] ?? FILE_TYPE_ICONS['default']
}
