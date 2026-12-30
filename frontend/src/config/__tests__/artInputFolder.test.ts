import { describe, expect, it } from 'vitest'
import { ART_FOLDER_CONFIG, getFolderConfigForChapter } from '@/config/fileManagerConfig'
import { folderCategoryForKey, normalizeCategory, sameCategory } from '@/features/projects/chapterFolders/folderUtils'

describe('Art track Input folder', () => {
  it('comes first on art chapters and uploads as "Art Input"', () => {
    const cfg = getFolderConfigForChapter('Ch 01 - Art')
    expect(Object.keys(cfg)).toEqual(['art_input', 'art', 'converted', 'misc', 'backup'])
    expect(cfg.art_input.label).toBe('Input')
    expect(cfg.art_input.category).toBe('Art Input')
    expect(ART_FOLDER_CONFIG.art.category).toBeUndefined()
  })

  it('is not added to other chapters', () => {
    expect('art_input' in getFolderConfigForChapter('Ch 01')).toBe(false)
    expect('art_input' in getFolderConfigForChapter('Inputs')).toBe(false)
  })

  it('normalizes the category like the backend', () => {
    expect(normalizeCategory('art input')).toBe('Art Input')
    expect(normalizeCategory('art_input')).toBe('Art Input')
    expect(sameCategory('Art Input', 'art input')).toBe(true)
    expect(sameCategory('Art Input', 'Art')).toBe(false)
    expect(folderCategoryForKey('art_input', 'Art Input', true)).toBe('Art Input')
  })
})
