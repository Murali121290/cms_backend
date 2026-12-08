/** @vitest-environment jsdom */
/**
 * Transition Notifications — stage owner / group email are read-only (from Stage Management).
 *
 *  - No owner picker and no owner-mode (both / group only / user only) control.
 *  - Read-only panel shows owner full name + group email, PM sentinel label, or "⚠ Not set".
 *  - "✎ Edit in Stage Management" links to /settings/stages?edit=<stage>.
 *  - "Project Created" is listed and editable like "Planning Approved".
 *  - Save never sends stage_owner_* / stage_group_email / stage_owner_mode.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const { apiMock } = vi.hoisted(() => ({
  apiMock: { get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))
vi.mock('@/api/client', () => ({ default: apiMock }))
vi.mock('@/api/clients', () => ({ clientsApi: { list: vi.fn().mockResolvedValue([]) } }))
vi.mock('@/api/workflows', () => ({ workflowsApi: { getAllStages: vi.fn().mockResolvedValue([]) } }))
vi.mock('@/api/users', () => ({ usersApi: { list: vi.fn().mockResolvedValue([]) } }))
vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import { StageTransitionNotifications } from '../StageTransitionNotifications'

const tpl = (extra: Record<string, unknown> = {}) => ({
  enabled: true, custom_message: '', to: ['{next_stage_owner_emails}'], cc: [],
  subject: 'Subj', body: 'Body', ...extra,
})
const CONFIG = {
  client_code: 'default',
  client_name: 'Default',
  is_custom: false,
  all_system_stages: [],
  stages: {
    'Language Editing': tpl({
      stage_owner_username: 'ramya', stage_owner_first_name: 'Ramya', stage_owner_last_name: 'Thangaraj',
      stage_owner_full_name: 'Ramya Thangaraj', stage_owner_email: 'ramya@example.com',
      stage_group_email: 'le-team@example.com', stage_owner_mode: 'group_only',
      stage_client_owners: [
        { client_code: 'BEP001', client_name: 'Business Expert Press', username: 'saranya', full_name: 'Saranya P', email: 'saranya@example.com' },
        { client_code: 'SPRNY00', client_name: 'Springer Nature', username: 'vinoth', full_name: 'Vinoth M', email: 'vinoth@example.com' },
      ],
    }),
    'Job Initiation': tpl({ stage_owner_username: '__project_pm__', stage_owner_first_name: "Project's PM" }),
    'Pre-editing': tpl(),
    'Planning Approved': tpl({ enabled: false, to: ['{workflow_stage_owners}'], subject: 'Plan approved {project_code}' }),
    'Project Created': tpl({ enabled: false, to: ['{workflow_stage_owners}'], cc: ['{project_manager_email}'], subject: 'Project created {project_code}' }),
    'Project Launch': tpl({ to: ['{workflow_stage_owners}'], subject: 'Project launch {project_code}' }),
    'Chapter Batch Planned': tpl({ to: ['{workflow_stage_owners}'], subject: '{project_code} : {batch_label}' }),
    'Art Batch Planned': tpl({ to: ['{workflow_stage_owners}'], subject: '{project_code} : Art {batch_label}' }),
    'Plan Updated': tpl({ to: ['{workflow_stage_owners}'], subject: 'Plan updated {project_code}' }),
  },
}

function renderPage() {
  return render(
    <MemoryRouter>
      <StageTransitionNotifications />
    </MemoryRouter>,
  )
}

describe('StageTransitionNotifications — read-only stage owner', () => {
  beforeEach(() => {
    apiMock.get.mockImplementation((url: string) => {
      if (url.endsWith('/stage-transitions/variables')) return Promise.resolve({ data: [] })
      if (url.endsWith('/stage-transitions')) {
        return Promise.resolve({ data: [{ client_code: 'default', client_name: 'Default', is_custom: false, has_file: true, stages_count: 5 }] })
      }
      if (url.includes('/stage-transitions/')) return Promise.resolve({ data: JSON.parse(JSON.stringify(CONFIG)) })
      if (url.includes('/stages')) return Promise.resolve({ data: [] })
      return Promise.resolve({ data: [] })
    })
    apiMock.put.mockResolvedValue({ data: { success: true, message: 'saved', client_code: 'default', is_custom: false } })
  })

  it('lists Project Created and Planning Approved, and flags stages without an owner', async () => {
    renderPage()
    expect(await screen.findByText('Project Created')).toBeTruthy()
    expect(screen.getByText('Planning Approved')).toBeTruthy()
    expect(screen.getAllByText('⚠ Not set in Stage Management').length).toBeGreaterThan(0)
    expect(screen.getByText('Ramya Thangaraj')).toBeTruthy()
    expect(screen.getByText("Project's PM (per project)")).toBeTruthy()
  })

  it('drawer shows a read-only owner panel with an Edit in Stage Management link, no picker or owner mode', async () => {
    renderPage()
    fireEvent.click(await screen.findByText('Language Editing'))
    const panel = await screen.findByTestId('stage-owner-readonly-panel')
    expect(within(panel).getByText('Stage owner · Group email — from Stage Management')).toBeTruthy()
    expect(within(panel).getByText('Ramya Thangaraj')).toBeTruthy()
    expect(within(panel).getByText('ramya@example.com')).toBeTruthy()
    expect(within(panel).getByText('le-team@example.com')).toBeTruthy()
    const link = within(panel).getByRole('link', { name: /Edit in Stage Management/ })
    expect(link.getAttribute('href')).toBe('/settings/stages?edit=Language%20Editing')

    expect(screen.queryByText(/Individual Stage Owner/)).toBeNull()
    expect(screen.queryByText('Group Mail Only')).toBeNull()
    expect(screen.queryByText('Lead User Only')).toBeNull()
    expect(screen.queryByPlaceholderText('e.g. preediting-team@company.com')).toBeNull()
    expect(within(panel).queryByRole('textbox')).toBeNull()
  })

  it('panel lists the stage client owners read-only', async () => {
    renderPage()
    fireEvent.click(await screen.findByText('Language Editing'))
    const list = await screen.findByTestId('stage-client-owners-readonly')
    expect(list.textContent).toContain('Client owners: BEP001 → Saranya P, SPRNY00 → Vinoth M')
    expect(within(list).queryByRole('textbox')).toBeNull()
    expect(within(list).queryByRole('combobox')).toBeNull()
  })

  it('panel has no client owners line when the stage has none', async () => {
    renderPage()
    fireEvent.click(await screen.findByText('Pre-editing'))
    await screen.findByTestId('stage-owner-readonly-panel')
    expect(screen.queryByTestId('stage-client-owners-readonly')).toBeNull()
  })

  it('shows the PM sentinel and Not set values in the panel', async () => {
    renderPage()
    fireEvent.click(await screen.findByText('Job Initiation'))
    let panel = await screen.findByTestId('stage-owner-readonly-panel')
    expect(within(panel).getByText("Project's PM (per project)")).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))

    fireEvent.click(screen.getByText('Pre-editing'))
    panel = await screen.findByTestId('stage-owner-readonly-panel')
    expect(within(panel).getAllByText('⚠ Not set in Stage Management')).toHaveLength(2)
  })

  it('lists the plan email templates as event templates', async () => {
    renderPage()
    for (const name of ['Project Launch', 'Chapter Batch Planned', 'Art Batch Planned', 'Plan Updated']) {
      expect(await screen.findByText(name)).toBeTruthy()
    }
    // Event templates show "All workflow stage owners", never "⚠ Not set" (only Pre-editing lacks an owner).
    expect(screen.getAllByText('All workflow stage owners').length).toBe(6)
  })

  it('Art Batch Planned drawer offers the stage-owners quick-add and the plan email placeholders', async () => {
    renderPage()
    fireEvent.click(await screen.findByText('Art Batch Planned'))
    expect(await screen.findByTestId('event-template-recipients-note')).toBeTruthy()
    expect(screen.queryByTestId('stage-owner-readonly-panel')).toBeNull()
    expect(screen.getByText('+WorkflowStageOwners')).toBeTruthy()
    const pills = screen.getByTestId('plan-email-placeholders')
    for (const key of ['{batch_label}', '{batch_chapters_table}', '{batch_schedule_table}', '{plan_changes_table}', '{art_summary_table}', '{track_summary}']) {
      expect(within(pills).getByRole('button', { name: key })).toBeTruthy()
    }
  })

  it('stage drawers do not show the plan email placeholders', async () => {
    renderPage()
    fireEvent.click(await screen.findByText('Language Editing'))
    await screen.findByTestId('stage-owner-readonly-panel')
    expect(screen.queryByTestId('plan-email-placeholders')).toBeNull()
  })

  it('Project Created is editable and save omits stage owner fields', async () => {
    renderPage()
    fireEvent.click(await screen.findByText('Project Created'))
    expect(await screen.findByTestId('event-template-recipients-note')).toBeTruthy()
    expect(screen.queryByTestId('stage-owner-readonly-panel')).toBeNull()
    expect(screen.getByText('+WorkflowStageOwners')).toBeTruthy()

    fireEvent.change(screen.getByDisplayValue('Project created {project_code}'), { target: { value: 'New project {project_code}' } })
    fireEvent.click(screen.getByRole('button', { name: /Save to DB/ }))

    await waitFor(() => expect(apiMock.put).toHaveBeenCalled())
    const [url, payload] = apiMock.put.mock.calls[0]
    expect(url).toContain('/stage-transitions/default')
    expect(payload.stages['Project Created'].subject).toBe('New project {project_code}')
    expect(payload.stages['Project Created'].to).toEqual(['{workflow_stage_owners}'])
    for (const cfg of Object.values(payload.stages) as Record<string, unknown>[]) {
      for (const k of ['stage_owner_username', 'stage_owner_first_name', 'stage_owner_last_name', 'stage_owner_full_name', 'stage_owner_email', 'stage_group_email', 'stage_client_owners', 'stage_owner_mode']) {
        expect(cfg).not.toHaveProperty(k)
      }
    }
  })
})
