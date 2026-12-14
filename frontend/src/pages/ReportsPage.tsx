import { useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { Card, CardBody } from '@/components/ui/Card'
import { FolderSearch, FileText, CalendarDays, ArrowRight, Briefcase, ClipboardList } from 'lucide-react'
import { useAuthStore } from '@/store/useAuthStore'
import { useSessionStore } from '@/stores/sessionStore'
import { useRBAC } from '@/hooks/useRBAC'
import { OperationsCard } from '@/Reports/Operations/OperationsCard'

export function ReportsPage() {
  const navigate = useNavigate()
  const sessionViewer = useSessionStore((s) => s.viewer)
  const authUser = useAuthStore((s) => s.user)
  const rbac = useRBAC()

  const { isAdmin, isProjectManagement } = useMemo(() => {
    const sessionRoles = sessionViewer?.roles || []
    const authStoreRoles = (authUser?.roles || []).map((r) =>
      typeof r === 'string' ? r : (r as any).name || ''
    )
    const userRoleStr = (authUser as any)?.role || (sessionViewer as any)?.role || ''
    const allRoles = Array.from(new Set([...sessionRoles, ...authStoreRoles, userRoleStr])).filter(Boolean)

    const admin =
      rbac.isAdmin ||
      allRoles.some((r) => r.toLowerCase().includes('admin'))

    const userTeam = sessionViewer?.team || (authUser as any)?.team || ''
    const userDesignation = (sessionViewer as any)?.designation || (authUser as any)?.designation || ''

    const pm =
      userTeam.toLowerCase().includes('project management') ||
      userTeam.toLowerCase().includes('management') ||
      allRoles.some((r) => {
        const low = r.toLowerCase()
        return low.includes('project manager') || low.includes('project management') || low.includes('pm')
      }) ||
      userDesignation.toLowerCase().includes('project manager') ||
      userDesignation.toLowerCase().includes('management')

    return { isAdmin: admin, isProjectManagement: pm }
  }, [sessionViewer, authUser, rbac])

  const canAccessMyWork = isAdmin || isProjectManagement

  const reportCards = [
    ...(canAccessMyWork
      ? [
          {
            title: 'My Projects',
            description: isAdmin
              ? 'PM Workspace: View assigned book portfolios, planning matrices, and current status across all Project Managers.'
              : 'Your assigned project portfolio: Track your managed books, planned schedules, and current operational stage status.',
            icon: Briefcase,
            path: '/reports/my-work',
            color: 'text-indigo-600 bg-indigo-50 dark:bg-indigo-950/30',
          },
        ]
      : []),
    {
      title: 'Project Info & Timeline Tracker',
      description: 'Search, filter, and track detailed project progress with timeline details and status indicators.',
      icon: FolderSearch,
      path: '/reports/project-schedule',
      color: 'text-blue-500 bg-blue-50 dark:bg-blue-950/30',
    },
    {
      title: 'Schedules Report & Exporter',
      description: 'Comprehensive operational reporting dashboard featuring charting, Excel exporting, and PDF generation.',
      icon: FileText,
      path: '/reports/schedule',
      color: 'text-emerald-500 bg-emerald-50 dark:bg-emerald-950/30',
      // comingSoon: true,
    },
    {
      title: 'Daily Operations Dashboard',
      description: "Day-to-day team schedules and stage-wise workload tracking tailored for today's active tasks.",
      icon: CalendarDays,
      path: '/reports/today-schedule',
      color: 'text-violet-500 bg-violet-50 dark:bg-violet-950/30',
    },
    {
      title: 'Current Schedules',
      description: 'All projects and clients: filter by client, project, workflow, stage and team, see stage vs MSS count, and export to Excel.',
      icon: ClipboardList,
      path: '/reports/operations?tab=schedules',
      color: 'text-amber-600 bg-amber-50 dark:bg-amber-950/30',
    },
  ]

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-3xl font-bold tracking-tight text-text">Reports Dashboard</h1>
        <p className="text-sm text-muted">
          Select a report below to analyze project schedules, track daily workloads, or export data.
        </p>
      </div>

      {/* Operations Center is admin-only for now; everyone else gets Current Schedules via its own card */}
      {isAdmin && <OperationsCard />}

      <div className={`grid grid-cols-1 ${canAccessMyWork ? 'sm:grid-cols-2 lg:grid-cols-5' : 'sm:grid-cols-2 lg:grid-cols-4'} gap-6`}>
        {reportCards.map((card) => {
          const Icon = card.icon
          return (
            <Card
              key={card.path}
              className={card.comingSoon
                ? 'opacity-60 cursor-not-allowed relative'
                : 'cursor-pointer group hover:border-primary/50 transition-all duration-200'}
              onClick={() => { if (!card.comingSoon) navigate(card.path) }}
            >
              <CardBody className="flex flex-col h-full justify-between p-6 gap-6">
                <div className="space-y-4">
                  <div className="flex items-center justify-between">
                    <div className={`w-12 h-12 rounded-xl flex items-center justify-center ${card.color}`}>
                      <Icon size={24} />
                    </div>
                    {card.comingSoon && (
                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-surface border border-border text-muted uppercase tracking-wider">
                        Coming Soon
                      </span>
                    )}
                  </div>
                  <div className="space-y-2">
                    <h3 className="text-lg font-semibold text-text group-hover:text-primary transition-colors">
                      {card.title}
                    </h3>
                    <p className="text-sm text-muted leading-relaxed">
                      {card.description}
                    </p>
                  </div>
                </div>

                {!card.comingSoon && (
                  <div className="flex items-center gap-2 text-xs font-semibold text-primary group-hover:translate-x-1 transition-transform">
                    <span>Open Report</span>
                    <ArrowRight size={14} />
                  </div>
                )}
              </CardBody>
            </Card>
          )
        })}
      </div>
    </div>
  )
}
