/**
 * One icon map for the main areas, shared by the Sidebar and the landing page (WorkflowPortalPage),
 * so the same area always shows the same icon.
 */
import { createElement, type ComponentType, type SVGProps } from 'react'
import { BarChart3, Briefcase } from 'lucide-react'

export interface NavIconProps extends Omit<SVGProps<SVGSVGElement>, 'ref'> {
  size?: number | string
  strokeWidth?: number | string
}

export type NavIcon = ComponentType<NavIconProps>

function svgIcon(displayName: string, children: { tag: string; attrs: Record<string, string | number> }[]): NavIcon {
  const Icon = ({ size = 24, strokeWidth = 2, ...rest }: NavIconProps) =>
    createElement(
      'svg',
      {
        xmlns: 'http://www.w3.org/2000/svg',
        width: size,
        height: size,
        viewBox: '0 0 24 24',
        fill: 'none',
        stroke: 'currentColor',
        strokeWidth,
        strokeLinecap: 'round',
        strokeLinejoin: 'round',
        'aria-hidden': true,
        'data-icon': displayName,
        ...rest,
      },
      ...children.map((c, i) => createElement(c.tag, { key: i, ...c.attrs })),
    )
  Icon.displayName = displayName
  return Icon
}

/** Book (same drawing as the landing page "Book Production" card). */
export const BookProductionIcon = svgIcon('book-production', [
  { tag: 'path', attrs: { d: 'M4 4.5A2.5 2.5 0 0 1 6.5 2H20v18H6.5A2.5 2.5 0 0 0 4 22.5z' } },
  { tag: 'path', attrs: { d: 'M4 4.5A2.5 2.5 0 0 0 6.5 7H20' } },
  { tag: 'path', attrs: { d: 'M9 12h7' } },
])

/** Journal (same drawing as the landing page "Journal Production" card). */
export const JournalProductionIcon = svgIcon('journal-production', [
  { tag: 'path', attrs: { d: 'M4 5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v15a1 1 0 0 1-1.4.9L13 19l-2.6 1.9A1 1 0 0 1 9 20V5z' } },
  { tag: 'path', attrs: { d: 'M17 6h1a2 2 0 0 1 2 2v11' } },
  { tag: 'path', attrs: { d: 'M7 7h6M7 10.5h6' } },
])

/** Grid (Operations & Services). */
export const OperationsIcon = svgIcon('operations', [
  { tag: 'rect', attrs: { x: 3, y: 3, width: 7, height: 7, rx: 1.5 } },
  { tag: 'rect', attrs: { x: 14, y: 3, width: 7, height: 7, rx: 1.5 } },
  { tag: 'rect', attrs: { x: 3, y: 14, width: 7, height: 7, rx: 1.5 } },
  { tag: 'rect', attrs: { x: 14, y: 14, width: 7, height: 7, rx: 1.5 } },
])

/** Users (People Hub). */
export const PeopleHubIcon = svgIcon('people-hub', [
  { tag: 'path', attrs: { d: 'M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2' } },
  { tag: 'circle', attrs: { cx: 9, cy: 7, r: 4 } },
  { tag: 'path', attrs: { d: 'M23 21v-2a4 4 0 0 0-3-3.87' } },
  { tag: 'path', attrs: { d: 'M16 3.13a4 4 0 0 1 0 7.75' } },
])

export const NAV_ICONS = {
  bookProduction: BookProductionIcon,
  journalProduction: JournalProductionIcon,
  operations: OperationsIcon,
  peopleHub: PeopleHubIcon,
  workspace: Briefcase as unknown as NavIcon,
  reports: BarChart3 as unknown as NavIcon,
} as const

export type NavIconKey = keyof typeof NAV_ICONS

/** Label used everywhere (sidebar, breadcrumbs, page titles). */
export const BOOK_PRODUCTION_LABEL = 'Book Production'
