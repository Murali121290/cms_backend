export interface PostProdService {
  id: string;
  title: string;
  description: string;
  icon: string; // Lucide icon name or identifier
  enabled: boolean;
  externalUrl?: string; // If set, opens this URL in a new tab instead of in-app navigation
}

export const POST_PROD_SERVICES: PostProdService[] = [
  {
    id: 'word-conversion',
    title: 'Word Conversion',
    description: 'Convert InDesign package files (.indd) or PDF files directly to structured DOCX manuscripts.',
    icon: 'FileText',
    enabled: true,
  },
  {
    id: 'slide-formatter',
    title: 'SlideFormatter',
    description: 'Format, style, and structure slide decks using automated layouts and template compliance checks.',
    icon: 'Layers',
    enabled: true,
  },
  {
    id: 'web-pdf-processor',
    title: 'Web PDF Processor',
    description: 'Process and enhance Web PDFs with bookmarks, hyperlinks, page setup, cover pages, and publication-ready formatting.',
    icon: 'FileCog',
    enabled: true,
  },
  {
    id: 'epub-css-matcher',
    title: 'EPUB CSS Matcher',
    description: 'Verify EPUB embedded stylesheets against master templates and identify CSS differences, encoding issues, and validation errors.',
    icon: 'BookOpen',
    enabled: true,
  },
  {
    id: 'epub-validator',
    title: 'EPUB Validator',
    description: 'Upload ZIP packages, run comprehensive XHTML checks, edit markup/CSS in the browser, check PDF parity, and export clean EPUBs.',
    icon: 'FileCheck',
    enabled: true,
  },
  {
    id: 'eoc-validator',
    title: 'G-W EOC/EOL Question Validator',
    description: 'Validate EOC/EOL assessment Word files against the extraction requirements: shuffle rules, answer asterisks, Title, Learning Outcome and Reference IDs.',
    icon: 'ListChecks',
    enabled: true,
  },
  {
    id: 'eoc-builder',
    title: 'G-W EOC Builder',
    description: 'Create EOC Word files from previous-edition chapters (.rtf / .docx) and answer keys: answers starred, Shuffle, Title, Learning Outcome and Reference lines added, then validated.',
    icon: 'FilePlus2',
    enabled: true,
  },
  {
    id: 'xml-conversion',
    title: 'PDF2XML Conversion',
    description: 'Upload PDFs and convert them into structured JATS or BITS XML formats with DTD validation.',
    icon: 'FileText',
    enabled: true,
  }
];
