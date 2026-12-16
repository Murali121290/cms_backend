/**
 * Who may edit a project's information (everything except Project Code and Client):
 * the project's PM / Hybrid PM, any Estimation Manager, or an Admin.
 *
 * The project detail / update responses carry the server's answer (`can_edit_info`); list endpoints
 * don't, so the same rule is applied here from the viewer's roles. The server still checks every save.
 */
export interface EditInfoProject {
  project_manager?: string | null
  hybrid_project_manager?: string | null
  can_edit_info?: boolean | null
}

export interface EditInfoViewer {
  username?: string | null
  isAdmin?: boolean
  roles?: string[]
}

const norm = (s: string) => s.toLowerCase().replace(/[\s_-]/g, '')

export function canEditProjectInfo(project: EditInfoProject | null | undefined, viewer: EditInfoViewer): boolean {
  if (!project) return false
  if (typeof project.can_edit_info === 'boolean') return project.can_edit_info
  if (viewer.isAdmin) return true
  if ((viewer.roles || []).some(r => norm(r) === 'estimationmanager')) return true
  const me = viewer.username || ''
  return !!me && (project.project_manager === me || project.hybrid_project_manager === me)
}
