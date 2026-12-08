/** @vitest-environment jsdom */
/**
 * Stage Management — Owner Role + Stage owner (person).
 *
 *  - Owner Role lists roles only (Roles master + roles on users), never HR designations
 *    or the old preset designation list; a saved non-role value is kept, marked "(not a role)".
 *  - Stage owner (person) lists active users with the selected role (case-insensitive, trimmed),
 *    "Show all users" lists everyone, and "Project's PM (per project)" saves the sentinel.
 *  - /settings/stages?edit=<stage> opens that stage's editor.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('@/api/stages', async importOriginal => {
  const actual = await importOriginal<typeof import('@/api/stages')>()
  return {
    ...actual,
    stagesApi: { list: vi.fn(), create: vi.fn(), update: vi.fn(), setStatus: vi.fn() },
  }
})
vi.mock('@/api/workflow', () => ({ rolesApi: { listActive: vi.fn() } }))
vi.mock('@/api/users', () => ({ usersApi: { list: vi.fn() } }))
vi.mock('@/api/clients', () => ({ clientsApi: { list: vi.fn() } }))
vi.mock('@/store/useStageActionsStore', () => {
  // Stable references — the page's loadAll depends on fetchMapping identity.
  const state = { definitions: [], fetchMapping: async () => {} }
  return { useStageActionsStore: () => state }
})
vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('../ProcessingActionsManager', () => ({ ProcessingActionsManager: () => null }))
vi.mock('../HandbackChecklistEditor', () => ({ HandbackChecklistEditor: () => null }))

import { stagesApi } from '@/api/stages'
import { rolesApi } from '@/api/workflow'
import { usersApi } from '@/api/users'
import { clientsApi } from '@/api/clients'
import { toast } from '@/store/useToastStore'
import { StageManagement } from '../StageManagement'

const baseStage = {
  description: null, sla_level1: null, sla_level2: null, sla_level3: null,
  pages_level1: null, pages_level2: null, pages_level3: null,
  roles: [], processing_actions: [], handback_checklist: [], direct_move: false,
  active_status: true, created_at: '2026-01-01',
}
const STAGES = [
  { ...baseStage, id: 1, stage_name: 'Language Editing', owner_designation: 'Team Lead - LE', owner_username: null, group_email: 'le-team@example.com' },
  { ...baseStage, id: 2, stage_name: 'Legacy', owner_designation: 'Senior Language Editor', owner_username: 'ramya', group_email: null },
]
const ROLES = [
  { id: 1, role_name: 'Team Lead - LE', team: 'LE', active_status: true, created_at: '' },
  { id: 2, role_name: 'Project Manager', team: 'PM', active_status: true, created_at: '' },
]
const user = (user_name: string, first_name: string, role: string, extra: Record<string, unknown> = {}) => ({
  user_name, first_name, last_name: '', email: `${user_name}@example.com`, active_status: true, role, designation: '', ...extra,
})
const USERS = [
  user('ramya', 'Ramya', 'Team Lead - LE', { designation: 'Senior Language Editor', last_name: 'Thangaraj' }),
  user('kiran', 'Kiran', ' team lead - le '),
  user('arun', 'Arun', 'Copyeditor', { designation: 'Typesetter' }),
  user('gone', 'Gone', 'Team Lead - LE', { active_status: false }),
]

function renderAt(url: string) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <StageManagement />
    </MemoryRouter>,
  )
}
const optionTexts = (select: HTMLElement) => within(select).getAllByRole('option').map(o => o.textContent)

describe('StageManagement — owner role & stage owner (person)', () => {
  beforeEach(() => {
    vi.mocked(stagesApi.list).mockResolvedValue(STAGES as never)
    vi.mocked(stagesApi.update).mockResolvedValue({} as never)
    vi.mocked(rolesApi.listActive).mockResolvedValue(ROLES as never)
    vi.mocked(usersApi.list).mockResolvedValue(USERS as never)
    vi.mocked(clientsApi.list).mockResolvedValue([] as never)
  })

  it('opens the edit modal from ?edit= and lists roles only as Owner Role options', async () => {
    renderAt('/settings/stages?edit=Language%20Editing')
    const roleSelect = await screen.findByLabelText('Owner Role')
    expect(screen.getByText('Edit Stage')).toBeTruthy()
    expect(screen.getByText('Role (User Management) that owns this stage.')).toBeTruthy()
    expect(optionTexts(roleSelect)).toEqual(['— Select role —', 'Copyeditor', 'Project Manager', 'Team Lead - LE'])
    // No HR designations, no preset designation list.
    expect(optionTexts(roleSelect)).not.toContain('Senior Language Editor')
    expect(optionTexts(roleSelect)).not.toContain('Typesetter')
    await waitFor(() => expect((roleSelect as HTMLSelectElement).value).toBe('Team Lead - LE'))
  })

  it('person picker lists active users with the selected role; Show all users lists everyone', async () => {
    renderAt('/settings/stages?edit=Language%20Editing')
    const personSelect = await screen.findByLabelText('Stage owner (default)')
    await waitFor(() => expect(optionTexts(personSelect).length).toBeGreaterThan(2))
    let opts = optionTexts(personSelect)
    expect(opts.slice(0, 2)).toEqual(['— Not set —', "Project's PM (per project)"])
    expect(opts).toContain('Kiran · kiran@example.com')
    expect(opts).toContain('Ramya Thangaraj · ramya@example.com')
    expect(opts.some(o => o?.startsWith('Arun'))).toBe(false)
    expect(opts.some(o => o?.startsWith('Gone'))).toBe(false)

    fireEvent.click(screen.getByLabelText('Show all users'))
    opts = optionTexts(personSelect)
    expect(opts).toContain('Arun · arun@example.com (Copyeditor)')
    expect(opts.some(o => o?.startsWith('Gone'))).toBe(false)

    // Changing the role re-filters the list.
    fireEvent.click(screen.getByLabelText('Show all users'))
    fireEvent.change(screen.getByLabelText('Owner Role'), { target: { value: 'Copyeditor' } })
    opts = optionTexts(personSelect)
    expect(opts).toContain('Arun · arun@example.com')
    expect(opts.some(o => o?.startsWith('Ramya'))).toBe(false)
  })

  it("saves Project's PM as the owner_username sentinel", async () => {
    renderAt('/settings/stages?edit=Language%20Editing')
    const personSelect = await screen.findByLabelText('Stage owner (default)')
    fireEvent.change(personSelect, { target: { value: '__project_pm__' } })
    expect(within(screen.getByTestId('preview-owner')).getByText("Project's PM (per project)")).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Update Stage' }))
    await waitFor(() => expect(stagesApi.update).toHaveBeenCalled())
    expect(stagesApi.update).toHaveBeenCalledWith('Language Editing', expect.objectContaining({
      owner_username: '__project_pm__',
      owner_designation: 'Team Lead - LE',
      group_email: 'le-team@example.com',
    }))
  })

  it('saves a named person as owner_username', async () => {
    renderAt('/settings/stages?edit=Language%20Editing')
    const personSelect = await screen.findByLabelText('Stage owner (default)')
    fireEvent.change(personSelect, { target: { value: 'kiran' } })
    fireEvent.click(screen.getByRole('button', { name: 'Update Stage' }))
    await waitFor(() => expect(stagesApi.update).toHaveBeenCalled())
    expect(vi.mocked(stagesApi.update).mock.calls[0][1]).toMatchObject({ owner_username: 'kiran' })
  })

  it('keeps a saved non-role value, marked "(not a role)"', async () => {
    renderAt('/settings/stages?edit=Legacy')
    const roleSelect = await screen.findByLabelText('Owner Role')
    expect(optionTexts(roleSelect)).toContain('Senior Language Editor (not a role)')
    expect((roleSelect as HTMLSelectElement).value).toBe('Senior Language Editor')
    // Saved owner outside the (empty) role filter is still selectable.
    expect((screen.getByLabelText('Stage owner (default)') as HTMLSelectElement).value).toBe('ramya')
  })

  it('list shows owner role, owner name or a Not set badge, and group email', async () => {
    renderAt('/settings/stages')
    const leCell = await screen.findByTestId('stage-owner-cell-Language Editing')
    expect(within(leCell).getByText('Team Lead - LE')).toBeTruthy()
    expect(within(leCell).getByText('⚠ Not set')).toBeTruthy()
    expect(within(leCell).getByText('le-team@example.com')).toBeTruthy()
    const legacyCell = screen.getByTestId('stage-owner-cell-Legacy')
    expect(within(legacyCell).getByText('Ramya Thangaraj')).toBeTruthy()
  })
})

// ── Phase 2 — Owner by client ─────────────────────────────────────────────────

const TS_STAGES = [
  {
    ...baseStage, id: 3, stage_name: 'Typesetting', owner_designation: 'Production Manager', owner_username: 'gnana',
    group_email: 'production@example.com',
    // Keys may differ in case/spacing from clients.division; the PM sentinel is never kept per client.
    client_owners: { BEP001: 'saranya', cgrn001: 'mehal', KLUPA02: '__project_pm__' },
  },
]
const TS_USERS = [
  user('gnana', 'Gnana', 'Production Manager', { last_name: 'Sekar K', customer_access: ['BEP001', 'SPRNY00', 'CGRN 001', 'KLUPA02'] }),
  user('saranya', 'Saranya', 'Production Manager', { last_name: 'P', customer_access: ['BEP001', 'KLUPA02'] }),
  // Old data: customer_access stored as a JSON string.
  user('vinoth', 'Vinoth', 'Production Manager', { last_name: 'M', customer_access: '["sprny00"]' }),
  user('mehal', 'Mehalinga', 'Production Manager', { last_name: 'Kumar', customer_access: ['CGRN 001'] }),
  user('noacc', 'Nobody', 'Production Manager', { customer_access: [] }),
  user('ramesh', 'Ramesh', 'Senior Compositor', { customer_access: ['BEP001'] }),
]
const client = (division: string, company: string, active_status = true) => ({ division, company, name_company: null, active_status })
const TS_CLIENTS = [
  client('BEP001', 'Business Expert Press'),
  client('SPRNY00', 'Springer Nature'),
  client('CGRN 001', 'Common Ground Research Networks'),
  client('KLUPA02', 'Kluwer'),
  client('OLD01', 'Old Client', false),
]

describe('StageManagement — owner by client', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(stagesApi.list).mockResolvedValue(TS_STAGES as never)
    vi.mocked(stagesApi.update).mockResolvedValue({} as never)
    vi.mocked(rolesApi.listActive).mockResolvedValue([
      { id: 3, role_name: 'Production Manager', team: 'PM', active_status: true, created_at: '' },
    ] as never)
    vi.mocked(usersApi.list).mockResolvedValue(TS_USERS as never)
    vi.mocked(clientsApi.list).mockResolvedValue(TS_CLIENTS as never)
  })

  const openEditor = async () => {
    renderAt('/settings/stages?edit=Typesetting')
    await screen.findByLabelText('Stage owner (default)')
    return screen.getByTestId('owner-by-client')
  }
  const checklist = () => screen.getByTestId('client-owner-checklist')
  const checklistCodes = () => within(checklist()).queryAllByRole('checkbox').map(c => c.getAttribute('aria-label'))
  const saveAndGetPayload = async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Update Stage' }))
    await waitFor(() => expect(stagesApi.update).toHaveBeenCalled())
    return vi.mocked(stagesApi.update).mock.calls[0][1]
  }

  it('relabels the default owner and groups client owners by person', async () => {
    const section = await openEditor()
    expect(screen.getByText(/Gets this stage's emails for every client not listed below\./)).toBeTruthy()
    const saranyaRow = within(section).getByTestId('client-owner-row-saranya')
    expect(within(saranyaRow).getByText('Saranya P')).toBeTruthy()
    expect(within(saranyaRow).getByText('saranya@example.com')).toBeTruthy()
    expect(within(saranyaRow).getByText('BEP001').getAttribute('title')).toBe('Business Expert Press')
    // Case-/space-insensitive key still resolves the client name.
    expect(within(within(section).getByTestId('client-owner-row-mehal')).getByText('cgrn001').getAttribute('title'))
      .toBe('Common Ground Research Networks')
    // PM sentinel is dropped per client.
    expect(within(section).queryByText('KLUPA02')).toBeNull()
  })

  it('add row: person first, then only that person\'s Customer access clients; Show all clients marks no access', async () => {
    await openEditor()
    expect(within(checklist()).getByText(/Choose a person first/)).toBeTruthy()
    expect(checklistCodes()).toEqual([])

    // Person picker uses the Owner Role filter (Ramesh is a Senior Compositor).
    const personSelect = screen.getByLabelText('Choose person')
    expect(optionTexts(personSelect)).toContain('Vinoth M · vinoth@example.com')
    expect(optionTexts(personSelect).some(o => o?.startsWith('Ramesh'))).toBe(false)

    // JSON-string access, case-insensitive match.
    fireEvent.change(personSelect, { target: { value: 'vinoth' } })
    expect(checklistCodes()).toEqual(['SPRNY00'])

    fireEvent.change(personSelect, { target: { value: 'saranya' } })
    expect(checklistCodes()).toEqual(['BEP001', 'KLUPA02'])
    expect(within(checklist()).getByText('(now Saranya P)')).toBeTruthy()

    fireEvent.change(personSelect, { target: { value: 'mehal' } })
    expect(checklistCodes()).toEqual(['CGRN 001'])
    expect(within(checklist()).getByText('(now Mehalinga Kumar)')).toBeTruthy()

    fireEvent.click(screen.getByLabelText(/Show all clients/))
    expect(checklistCodes()).toEqual(['BEP001', 'CGRN 001', 'KLUPA02', 'SPRNY00']) // inactive client excluded
    expect(within(checklist()).getAllByText('· no access')).toHaveLength(3)
    expect(within(checklist()).getByText('(now Saranya P)')).toBeTruthy()
  })

  it('shows a hint when the person has no Customer access', async () => {
    await openEditor()
    fireEvent.change(screen.getByLabelText('Choose person'), { target: { value: 'noacc' } })
    expect(within(checklist()).getByText(/no clients in Customer access/)).toBeTruthy()
    expect(checklistCodes()).toEqual([])
  })

  it('requires a person and at least one client before adding', async () => {
    await openEditor()
    fireEvent.click(screen.getByRole('button', { name: '＋ Add' }))
    expect(screen.getByText('Choose a person and tick at least one client.')).toBeTruthy()
  })

  it('＋ Add moves a client from its previous owner (one owner per client) and saves client_owners', async () => {
    const section = await openEditor()
    fireEvent.change(screen.getByLabelText('Choose person'), { target: { value: 'vinoth' } })
    fireEvent.click(screen.getByLabelText(/Show all clients/))
    fireEvent.click(within(checklist()).getByLabelText('BEP001'))
    fireEvent.click(within(checklist()).getByLabelText('SPRNY00'))
    fireEvent.click(within(checklist()).getByLabelText('CGRN 001'))
    fireEvent.click(screen.getByRole('button', { name: '＋ Add' }))

    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('(moved from previous owner)'))
    expect(within(section).queryByTestId('client-owner-row-saranya')).toBeNull()
    expect(within(section).queryByTestId('client-owner-row-mehal')).toBeNull()
    const vinothRow = within(section).getByTestId('client-owner-row-vinoth')
    expect(within(vinothRow).getByText('BEP001')).toBeTruthy()
    expect(within(vinothRow).getByText('SPRNY00')).toBeTruthy()
    expect(within(vinothRow).getByText('CGRN 001')).toBeTruthy()

    const payload = await saveAndGetPayload()
    expect(payload.client_owners).toEqual({ BEP001: 'vinoth', SPRNY00: 'vinoth', 'CGRN 001': 'vinoth' })
    expect(payload.owner_username).toBe('gnana')
  })

  it('✕ removes one client and 🗑 removes all of a person\'s clients', async () => {
    const section = await openEditor()
    fireEvent.change(screen.getByLabelText('Choose person'), { target: { value: 'saranya' } })
    fireEvent.click(within(checklist()).getByLabelText('KLUPA02'))
    fireEvent.click(screen.getByRole('button', { name: '＋ Add' }))
    const saranyaRow = within(section).getByTestId('client-owner-row-saranya')
    expect(within(saranyaRow).getByText('KLUPA02')).toBeTruthy()

    fireEvent.click(within(saranyaRow).getByRole('button', { name: 'Remove BEP001' }))
    expect(within(saranyaRow).queryByText('BEP001')).toBeNull()

    fireEvent.click(within(section).getByRole('button', { name: "Remove all of Mehalinga Kumar's clients" }))
    expect(within(section).queryByTestId('client-owner-row-mehal')).toBeNull()

    const payload = await saveAndGetPayload()
    expect(payload.client_owners).toEqual({ KLUPA02: 'saranya' })
  })

  it('removing every client owner saves an empty map and shows the default-only note', async () => {
    const section = await openEditor()
    fireEvent.click(within(section).getByRole('button', { name: "Remove all of Saranya P's clients" }))
    fireEvent.click(within(section).getByRole('button', { name: "Remove all of Mehalinga Kumar's clients" }))
    expect(within(section).getByText('No client-specific owners. Every client uses the default.')).toBeTruthy()
    const payload = await saveAndGetPayload()
    expect(payload.client_owners).toEqual({})
  })

  it('list and live preview show "+N client owners" with a client → person tooltip', async () => {
    renderAt('/settings/stages')
    const badge = await screen.findByTestId('stage-client-owners-Typesetting')
    expect(badge.textContent).toBe('+2 client owners')
    expect(badge.getAttribute('title')).toBe('BEP001 → Saranya P\ncgrn001 → Mehalinga Kumar')

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    const preview = await screen.findByTestId('preview-client-owners')
    expect(preview.textContent).toBe('+2 client owners')
  })
})
