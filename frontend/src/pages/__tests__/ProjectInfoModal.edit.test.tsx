import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/api/projects', () => ({
  projectsApi: {
    update: vi.fn(),
    getDocuments: vi.fn(() => Promise.resolve([])),
    getDocumentViewUrl: () => '#',
    getDocumentDownloadUrl: () => '#',
  },
}))
vi.mock('@/api/chapters', () => ({ chaptersApi: { getByProject: vi.fn(() => Promise.resolve([])) } }))
vi.mock('@/stores/usersStore', () => {
  const state = {
    users: [{ user_name: 'pm_u', first_name: 'Priya', last_name: '', active_status: true, role: 'Project Manager' }],
    fetchUsers: () => {},
    getUserDisplayNameByUsername: (u: string) => (u === 'pm_u' ? 'Priya' : u),
  }
  const useUsersStore: any = (sel: (s: typeof state) => unknown) => sel(state)
  useUsersStore.getState = () => state
  return { useUsersStore }
})

import { projectsApi, type Project } from '@/api/projects'
import { ProjectInfoModal, projectAuthor } from '../ProjectInfoModal'
import { canEditProjectInfo } from '@/utils/projectEdit'

const project = {
  id: 7, code: 'LWW_01', project_code: 'LWW_01', client_id: 3, client_name: 'LWW Health',
  project_title: 'Clinical Handbook', status: 'Active', author_name: 'Sharon Jensen',
  division_code: 'LWW001', category: 'Book', manuscript_pages: 300, actual_pages: 0,
  file_details: {
    sample_chapter: 'Chapter 3',
    info_history: [{ at: '2026-12-10T10:00:00+00:00', by: 'pm_u', changes: { project_title: ['Old title', 'Clinical Handbook'] } }],
  },
} as unknown as Project

describe('ProjectInfoModal — edit project information', () => {
  beforeEach(() => vi.mocked(projectsApi.update).mockReset())

  it('locks code and client, and sends only the changed information', async () => {
    vi.mocked(projectsApi.update).mockResolvedValue(project)
    render(<ProjectInfoModal project={project} open mode="edit" onClose={() => {}} onUpdated={() => {}} />)

    expect(screen.getByTestId('locked-project-code').textContent).toContain('LWW_01')
    expect(screen.getByTestId('locked-customer-name').textContent).toContain('LWW Health')
    expect((screen.getByLabelText('Author') as HTMLInputElement).value).toBe('Sharon Jensen')
    expect((screen.getByLabelText('Sample Chapter') as HTMLInputElement).value).toBe('Chapter 3')

    fireEvent.change(screen.getByLabelText('Project Title'), { target: { value: 'Clinical Handbook 2e' } })
    fireEvent.change(screen.getByLabelText('Author'), { target: { value: 'Ali Hashemi' } })
    fireEvent.change(screen.getByLabelText('Manuscript Pages'), { target: { value: '420' } })
    fireEvent.click(screen.getByText('Save Changes'))

    await waitFor(() => expect(projectsApi.update).toHaveBeenCalled())
    const body = vi.mocked(projectsApi.update).mock.calls[0][1] as Record<string, unknown>
    expect(body.project_title).toBe('Clinical Handbook 2e')
    expect(body.author_name).toBe('Ali Hashemi')
    expect(body.manuscript_pages).toBe(420)
    expect(body.category).toBeUndefined()          // unchanged → not sent
    expect(body.sample_chapter).toBeUndefined()
    expect('project_code' in body).toBe(false)
    expect('client_id' in body).toBe(false)
  })

  it('view mode shows the author and the change history', () => {
    render(<ProjectInfoModal project={project} open mode="view" onClose={() => {}} onUpdated={() => {}} />)
    expect(screen.getByText('Sharon Jensen')).toBeTruthy()
    const hist = screen.getByTestId('info-history').textContent || ''
    expect(hist).toContain('Priya')
    expect(hist).toContain('Old title')
    expect(hist).toContain('Clinical Handbook')
  })
})

describe('projectAuthor / canEditProjectInfo', () => {
  it('author falls back to the PO details', () => {
    expect(projectAuthor({ file_details: { author_names: ['A', 'B'] } } as unknown as Project)).toBe('A, B')
  })

  it('server flag wins; otherwise PM / Hybrid PM / Estimation Manager / Admin', () => {
    const p = { project_manager: 'pm_u', hybrid_project_manager: 'hpm' }
    expect(canEditProjectInfo({ ...p, can_edit_info: false }, { username: 'pm_u' })).toBe(false)
    expect(canEditProjectInfo(p, { username: 'pm_u' })).toBe(true)
    expect(canEditProjectInfo(p, { username: 'hpm' })).toBe(true)
    expect(canEditProjectInfo(p, { username: 'x', roles: ['Estimation Manager'] })).toBe(true)
    expect(canEditProjectInfo(p, { username: 'x', isAdmin: true })).toBe(true)
    expect(canEditProjectInfo(p, { username: 'ashok', roles: ['Team Lead - Editorial'] })).toBe(false)
    expect(canEditProjectInfo(p, { username: 'x', roles: ['Estimation Operator'] })).toBe(false)
  })
})
