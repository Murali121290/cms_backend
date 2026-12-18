import { Suspense, lazy, type ComponentType } from 'react'
import { createBrowserRouter, RouterProvider, Navigate, useLocation, useParams } from 'react-router-dom'
import { AppLayout } from '@/layouts/AppLayout'
import { ProtectedRoute } from '@/components/ProtectedRoute'
import { RoleGuard } from '@/components/RoleGuard'
import { FullPageSpinner } from '@/components/ui/Spinner'
import { registerRouterNavigate } from '@/routes/navigate'
import { ROLE_PERMISSIONS } from '@/config/rbacConfig'
import { useRBAC } from '@/hooks/useRBAC'

function lazyPage<K extends string, T extends { [P in K]: ComponentType<any> }>(
  loader: () => Promise<T>,
  exportName: K,
) {
  return lazy(() => loader().then((m) => ({ default: m[exportName] })))
}

const LoginPage = lazyPage(() => import('@/pages/LoginPage'), 'LoginPage')
const WorkflowPortalPage = lazyPage(() => import('@/pages/WorkflowPortalPage'), 'WorkflowPortalPage')
const RegisterPage = lazyPage(() => import('@/pages/RegisterPage'), 'RegisterPage')
const ForgotPasswordPage = lazyPage(() => import('@/pages/ForgotPasswordPage'), 'ForgotPasswordPage')
const DashboardPage = lazyPage(() => import('@/pages/DashboardPage'), 'DashboardPage')
const WorkspacePage = lazyPage(() => import('@/pages/WorkspacePage'), 'WorkspacePage')
const Settings = lazyPage(() => import('@/pages/Settings'), 'Settings')
const UserManagement = lazyPage(() => import('@/pages/settings/UserManagement'), 'UserManagement')
const CustomerManagement = lazyPage(() => import('@/pages/settings/CustomerManagement'), 'CustomerManagement')
const StageManagement = lazyPage(() => import('@/pages/settings/StageManagement'), 'StageManagement')
const HandbackChecklistSettings = lazyPage(() => import('@/pages/settings/HandbackChecklistSettings'), 'HandbackChecklistSettings')
const RolesManagement = lazyPage(() => import('@/pages/settings/RolesManagement'), 'RolesManagement')
const WorkflowManagement = lazyPage(() => import('@/pages/settings/WorkflowManagement'), 'WorkflowManagement')
const QueueManagement = lazyPage(() => import('@/pages/settings/QueueManagement'), 'QueueManagement')
const FileNamingFormats = lazyPage(() => import('@/pages/settings/FileNamingFormats'), 'FileNamingFormats')
const StageTransitionNotifications = lazyPage(() => import('@/pages/settings/StageTransitionNotifications'), 'StageTransitionNotifications')
const Clients = lazyPage(() => import('@/pages/Clients'), 'Clients')
const ClientProjects = lazyPage(() => import('@/pages/ClientProjects'), 'ClientProjects')
const CreateProjectPage = lazyPage(() => import('@/pages/CreateProjectPage'), 'CreateProjectPage')
const ProjectWorkflow = lazyPage(() => import('@/pages/ProjectWorkflow'), 'ProjectWorkflow')
const MaInputsPage = lazyPage(() => import('@/pages/MaInputsPage'), 'MaInputsPage')
const ProjectPlanningPage = lazyPage(() => import('@/pages/ProjectPlanningPage'), 'ProjectPlanningPage')
const FileMappingPage = lazyPage(() => import('@/pages/FileMappingPage'), 'FileMappingPage')
const ChapterEditorPage = lazyPage(() => import('@/pages/ChapterEditorPage'), 'ChapterEditorPage')
const Placeholder = lazyPage(() => import('@/pages/Placeholder'), 'Placeholder')
const ProjectsPage = lazyPage(() => import('@/pages/ProjectsPage'), 'ProjectsPage')
const ChapterDetailPage = lazyPage(() => import('@/pages/ChapterDetailPage'), 'ChapterDetailPage')

const TechnicalReviewPage = lazyPage(() => import('@/pages/TechnicalReviewPage'), 'TechnicalReviewPage')
const TechnicalEditorPage = lazyPage(() => import('@/pages/TechnicalEditorPage'), 'TechnicalEditorPage')
const StructuringReviewPage = lazyPage(() => import('@/pages/StructuringReviewPage'), 'StructuringReviewPage')
const LanguageReviewPage = lazyPage(() => import('@/pages/LanguageReviewPage'), 'LanguageReviewPage')
const ReferenceValidationReviewPage = lazyPage(() => import('@/pages/ReferenceValidationReviewPage'), 'ReferenceValidationReviewPage')

const UnifiedReviewEditorPage = lazyPage(() => import('@/pages/UnifiedReviewEditorPage'), 'UnifiedReviewEditorPage')
const FileEditorPage = lazyPage(() => import('@/pages/FileEditorPage'), 'FileEditorPage')
const DocxEditorPage = lazyPage(() => import('@/pages/DocxEditorPage'), 'DocxEditorPage')
const TermLibraryPage = lazyPage(() => import('@/pages/TermLibraryPage'), 'TermLibraryPage')
const EditorialStandardsPage = lazyPage(() => import('@/pages/EditorialStandardsPage'), 'EditorialStandardsPage')

function EditorialRedirect({ tab }: { tab: string }) {
  const { projectId } = useParams()
  return <Navigate to={`/projects/${projectId}/editorial?tab=${tab}`} replace />
}
import { ImageReviewPage } from '@/features/imageReview/ImageReviewPage'
import { ActiveLocksPage } from '@/features/fileLocks/ActiveLocksPage'
import { ReportsPage } from '@/pages/ReportsPage'
import ScheduleReport from '@/Reports/ScheduleReport'
import TodaySchedule from '@/Reports/TodaySchedule'
import ProjectSchedule from '@/Reports/ProjectSchedule'
import MyWorkReport from '@/Reports/MyWorkReport'
import { PostProduction } from '@/pages/PostProduction'
import { PostProdWordConversion } from '@/pages/PostProdWordConversion'
import { PostProdChaptersPage } from '@/pages/PostProdChaptersPage'
import { PostProdCssMatcher } from '@/pages/PostProdCssMatcher'
import { PostProdEocValidator } from '@/pages/PostProdEocValidator'
import { PostProdEocBuilder } from '@/pages/PostProdEocBuilder'
import { PostProdEpubValidator } from '@/pages/PostProdEpubValidator'
import { PostProdEpubValidatorFiles } from '@/pages/PostProdEpubValidatorFiles'
import { PostProdSlideFormatter } from '@/pages/PostProdSlideFormatter'
import { PostProdXmlConversion } from '@/pages/PostProdXmlConversion'
import { PostProdXmlConversionEditor } from '@/pages/PostProdXmlConversionEditor'
import { JournalArticleEditorPage } from '@/pages/JournalArticleEditorPage'
import { JournalClientsPage } from '@/pages/journals/JournalClientsPage'
import { JournalClientPage } from '@/pages/journals/JournalClientPage'
import { CreateJournalPage } from '@/pages/journals/CreateJournalPage'
import { JournalArticlesPage } from '@/pages/journals/JournalArticlesPage'
import { JournalArticleFilesPage } from '@/pages/journals/JournalArticleFilesPage'
import { JournalSettingsPage } from '@/pages/journals/JournalSettingsPage'
import { BodInternalPage } from '@/pages/books_on_demand/BodInternalPage'
import { BodDispatchedPage } from '@/pages/books_on_demand/BodDispatchedPage'
import { BodSuspendedPage } from '@/pages/books_on_demand/BodSuspendedPage'
import { BodInternalJobPage } from '@/pages/books_on_demand/BodInternalJobPage'
import { BodCustomerReportPage } from '@/pages/books_on_demand/BodCustomerReportPage'
import { BodIgnoreAnalysisReportPage } from '@/pages/books_on_demand/BodIgnoreAnalysisReportPage'
import { PostProdWebPdfProcessor } from '@/pages/PostProdWebPdfProcessor'
import { ROLE_PERMISSIONS } from '@/config/rbacConfig'
import { useRBAC } from '@/hooks/useRBAC'
const ImageReviewPage = lazyPage(() => import('@/features/imageReview/ImageReviewPage'), 'ImageReviewPage')
const ActiveLocksPage = lazyPage(() => import('@/features/fileLocks/ActiveLocksPage'), 'ActiveLocksPage')
const ReportsPage = lazyPage(() => import('@/pages/ReportsPage'), 'ReportsPage')
const ScheduleReport = lazy(() => import('@/Reports/ScheduleReport'))
const TodaySchedule = lazy(() => import('@/Reports/TodaySchedule'))
const ProjectSchedule = lazy(() => import('@/Reports/ProjectSchedule'))
const MyWorkReport = lazy(() => import('@/Reports/MyWorkReport'))
const OperationsPage = lazy(() => import('@/Reports/Operations/OperationsPage'))
const PostProduction = lazyPage(() => import('@/pages/PostProduction'), 'PostProduction')
const PostProdWordConversion = lazyPage(() => import('@/pages/PostProdWordConversion'), 'PostProdWordConversion')
const PostProdChaptersPage = lazyPage(() => import('@/pages/PostProdChaptersPage'), 'PostProdChaptersPage')
const PostProdCssMatcher = lazyPage(() => import('@/pages/PostProdCssMatcher'), 'PostProdCssMatcher')
const PostProdEocValidator = lazyPage(() => import('@/pages/PostProdEocValidator'), 'PostProdEocValidator')
const PostProdEocBuilder = lazyPage(() => import('@/pages/PostProdEocBuilder'), 'PostProdEocBuilder')
const PostProdEpubValidator = lazyPage(() => import('@/pages/PostProdEpubValidator'), 'PostProdEpubValidator')
const PostProdEpubValidatorFiles = lazyPage(() => import('@/pages/PostProdEpubValidatorFiles'), 'PostProdEpubValidatorFiles')
const PostProdSlideFormatter = lazyPage(() => import('@/pages/PostProdSlideFormatter'), 'PostProdSlideFormatter')
const PostProdXmlConversion = lazyPage(() => import('@/pages/PostProdXmlConversion'), 'PostProdXmlConversion')
const PostProdXmlConversionEditor = lazyPage(() => import('@/pages/PostProdXmlConversionEditor'), 'PostProdXmlConversionEditor')
const JournalArticleEditorPage = lazyPage(() => import('@/pages/JournalArticleEditorPage'), 'JournalArticleEditorPage')
const JournalClientsPage = lazyPage(() => import('@/pages/journals/JournalClientsPage'), 'JournalClientsPage')
const JournalClientPage = lazyPage(() => import('@/pages/journals/JournalClientPage'), 'JournalClientPage')
const CreateJournalPage = lazyPage(() => import('@/pages/journals/CreateJournalPage'), 'CreateJournalPage')
const JournalArticlesPage = lazyPage(() => import('@/pages/journals/JournalArticlesPage'), 'JournalArticlesPage')
const JournalArticleFilesPage = lazyPage(() => import('@/pages/journals/JournalArticleFilesPage'), 'JournalArticleFilesPage')
const JournalSettingsPage = lazyPage(() => import('@/pages/journals/JournalSettingsPage'), 'JournalSettingsPage')
const BodInternalPage = lazyPage(() => import('@/pages/books_on_demand/BodInternalPage'), 'BodInternalPage')
const BodInternalJobPage = lazyPage(() => import('@/pages/books_on_demand/BodInternalJobPage'), 'BodInternalJobPage')
const BodCustomerReportPage = lazyPage(() => import('@/pages/books_on_demand/BodCustomerReportPage'), 'BodCustomerReportPage')
const PostProdWebPdfProcessor = lazyPage(() => import('@/pages/PostProdWebPdfProcessor'), 'PostProdWebPdfProcessor')

const EcTool = lazyPage(() => import('@/pages/EcTool'), 'EcTool')
const EcProjects = lazyPage(() => import('@/pages/EcProjects'), 'EcProjects')
const EcProjectDetail = lazyPage(() => import('@/pages/EcProjectDetail'), 'EcProjectDetail')
const EcBatch = lazyPage(() => import('@/pages/EcBatch'), 'EcBatch')
const EcDashboard = lazyPage(() => import('@/pages/EcDashboard'), 'EcDashboard')

/** The workbench on a project's chapters (/ec-tool/projects/:id/work). */
function EcProjectWork() {
  const { id } = useParams()
  return <EcTool key={id} projectId={Number(id)} />
}

function EcToolGuard({ children }: { children: React.ReactNode }) {
  const { hasPermission } = useRBAC()
  if (!hasPermission('access_ec_tool')) {
    return <Navigate to="/" replace />
  }
  return <>{children}</>
}

function PostProdGuard({ children }: { children: React.ReactNode }) {
  const { canAccess, viewer } = useRBAC()
  const isAccessUser =
    viewer?.team === 'Accessibility Team' ||
    Boolean((viewer as any)?.role && String((viewer as any).role).toLowerCase().includes('accessibility')) ||
    Boolean((viewer as any)?.roles && (viewer as any).roles.some((r: any) => String(typeof r === 'string' ? r : r.name).toLowerCase().includes('accessibility')))

  const hasAccess = canAccess(ROLE_PERMISSIONS.access_post_production) || isAccessUser
  if (!hasAccess) {
    return <Navigate to="/" replace />
  }
  return <>{children}</>
}

// The Structuring Review page hosts the Reference Review as an inner tab
// (see StructuringReviewPage's ?tab=reference). Legacy .../reference-review
// URLs redirect into it. Any pre-existing query params are preserved.
function ReferenceTabRedirect() {
  const { clientId, projectId, chapterId, fileId } = useParams()
  const location = useLocation()
  const base = clientId
    ? `/clients/${clientId}/projects/${projectId}/chapters/${chapterId}/files/${fileId}/structuring-review`
    : `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/structuring-review`
  const params = new URLSearchParams(location.search)
  params.set('tab', 'reference')
  return <Navigate to={`${base}?${params.toString()}${location.hash}`} replace />
}

// Back-compat for the intermediate .../review?view= URLs that briefly existed.
function LegacyFileReviewRedirect() {
  const { clientId, projectId, chapterId, fileId } = useParams()
  const location = useLocation()
  const params = new URLSearchParams(location.search)
  const view = params.get('view') === 'reference' ? 'reference' : 'editor'
  params.delete('view')
  params.set('tab', view)
  const base = clientId
    ? `/clients/${clientId}/projects/${projectId}/chapters/${chapterId}/files/${fileId}/structuring-review`
    : `/projects/${projectId}/chapters/${chapterId}/files/${fileId}/structuring-review`
  return <Navigate to={`${base}?${params.toString()}${location.hash}`} replace />
}

export const router = createBrowserRouter([
  // ── Public routes ──────────────────────────────────────────────────────────
  { path: '/portal', element: <WorkflowPortalPage /> },
  { path: '/login', element: <LoginPage /> },
  { path: '/register', element: <RegisterPage /> },
  { path: '/forgot-password', element: <ForgotPasswordPage /> },

  // ── Protected routes ───────────────────────────────────────────────────────
  {
    path: '/',
    element: (
      <ProtectedRoute>
        <AppLayout />
      </ProtectedRoute>
    ),
    children: [
      { index: true, element: <DashboardPage /> },
      { path: 'dashboard', element: <DashboardPage /> },
      { path: 'workspace', element: <WorkspacePage /> },

      { path: 'clients', element: <Clients /> },
      { path: 'journal-production', element: <JournalClientsPage /> },
      { path: 'ec-tool', element: <EcToolGuard><EcProjects /></EcToolGuard> },
      { path: 'ec-tool/run', element: <EcToolGuard><EcTool /></EcToolGuard> },
      { path: 'ec-tool/dashboard', element: <EcToolGuard><EcDashboard /></EcToolGuard> },
      { path: 'ec-tool/projects/:id', element: <EcToolGuard><EcProjectDetail /></EcToolGuard> },
      { path: 'ec-tool/projects/:id/batch', element: <EcToolGuard><EcBatch /></EcToolGuard> },
      { path: 'ec-tool/projects/:id/work', element: <EcToolGuard><EcProjectWork /></EcToolGuard> },
      { path: 'journal-production/clients/:clientId', element: <JournalClientPage /> },
      { path: 'journal-production/clients/:clientId/journals/new', element: <CreateJournalPage /> },
      { path: 'journal-production/journals/:journalId', element: <JournalArticlesPage /> },
      { path: 'journal-production/journals/:journalId/settings', element: <JournalSettingsPage /> },
      { path: 'journal-production/articles/:articleId', element: <JournalArticleFilesPage /> },
      // Book review pages on a journal article's shadow file (?journalArticle=<id>, see useJournalReviewMode)
      { path: 'journal-production/review/structuring/:projectId/:fileId', element: <StructuringReviewPage /> },
      { path: 'journal-production/review/technical/:projectId/:fileId', element: <TechnicalReviewPage /> },
      { path: 'journal-production/review/language/:projectId/:fileId', element: <LanguageReviewPage /> },
      { path: 'clients/:clientId/projects', element: <ClientProjects /> },
      { path: 'clients/:clientId/projects/new', element: <CreateProjectPage /> },

      {
        path: 'clients/:clientId/projects/:projectId',
        element: <ProjectWorkflow />,
      },
      {
        path: 'clients/:clientId/projects/:projectId/inputs',
        element: <MaInputsPage />,
      },
      {
        path: 'clients/:clientId/projects/:id/mapping',
        element: <FileMappingPage />,
      },
      {
        path: 'clients/:clientId/projects/:projectId/planning',
        element: <ProjectPlanningPage />,
      },
      {
        path: 'clients/:clientId/projects/:projectId/chapters/:chapterId',
        element: <ChapterDetailPage />,
      },
      {
        path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files',
        element: <ChapterDetailPage />,
      },
      {
        path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/view/:subfolder/:filename',
        element: <ChapterEditorPage />,
      },

      { path: 'projects/:projectId', element: <ProjectWorkflow /> },
      { path: 'projects/:projectId/inputs', element: <MaInputsPage /> },
      { path: 'projects/:id/mapping', element: <FileMappingPage /> },
      { path: 'projects/:projectId/planning', element: <ProjectPlanningPage /> },
      { path: 'projects/:projectId/chapters/:chapterId', element: <ChapterDetailPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/files', element: <ChapterDetailPage /> },
      {
        path: 'projects/:projectId/chapters/:chapterId/view/:subfolder/:filename',
        element: <ChapterEditorPage />,
      },

      // ── File-level pages (projects prefix) ──────────────────────────────────
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/edit', element: <FileEditorPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/wysiwyg', element: <DocxEditorPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/review', element: <LegacyFileReviewRedirect /> },
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/structuring-review', element: <StructuringReviewPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/language-review', element: <LanguageReviewPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/technical-review', element: <TechnicalReviewPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/technical-editor', element: <TechnicalEditorPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/reference-review', element: <ReferenceTabRedirect /> },
      { path: 'projects/:projectId/chapters/:chapterId/files/:fileId/unified-review', element: <UnifiedReviewEditorPage /> },

      // ── File-level pages (clients prefix) ───────────────────────────────────
      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/edit', element: <FileEditorPage /> },
      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/wysiwyg', element: <DocxEditorPage /> },
      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/review', element: <LegacyFileReviewRedirect /> },
      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/structuring-review', element: <StructuringReviewPage /> },
      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/language-review', element: <LanguageReviewPage /> },
      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/technical-review', element: <TechnicalReviewPage /> },

      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/technical-editor', element: <TechnicalEditorPage /> },
      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/reference-review', element: <ReferenceTabRedirect /> },
      { path: 'clients/:clientId/projects/:projectId/chapters/:chapterId/files/:fileId/unified-review', element: <UnifiedReviewEditorPage /> },

      { path: 'projects', element: <ProjectsPage /> },
      { path: 'chapters', element: <Placeholder title="Chapters" /> },
      { path: 'post-production', element: <PostProdGuard><PostProduction /></PostProdGuard> },
      { path: 'post-production/word-conversion', element: <PostProdGuard><PostProdWordConversion /></PostProdGuard> },
      { path: 'post-production/word-conversion/:projectId', element: <PostProdGuard><PostProdChaptersPage /></PostProdGuard> },
      { path: 'post-production/epub-css-matcher', element: <PostProdGuard><PostProdCssMatcher /></PostProdGuard> },
      { path: 'post-production/eoc-validator', element: <PostProdGuard><PostProdEocValidator /></PostProdGuard> },
      { path: 'post-production/eoc-builder', element: <PostProdGuard><PostProdEocBuilder /></PostProdGuard> },
      { path: 'post-production/epub-validator', element: <PostProdGuard><PostProdEpubValidator /></PostProdGuard> },
      { path: 'post-production/epub-validator/:projectId', element: <PostProdGuard><PostProdEpubValidatorFiles /></PostProdGuard> },
      { path: 'post-production/slide-formatter', element: <PostProdGuard><PostProdSlideFormatter /></PostProdGuard> },
      { path: 'post-production/xml-conversion', element: <PostProdGuard><PostProdXmlConversion /></PostProdGuard> },
      { path: 'post-production/xml-conversion/:projectId', element: <PostProdGuard><PostProdXmlConversionEditor /></PostProdGuard> },
      { path: 'journal-article-editor', element: <JournalArticleEditorPage /> },
      { path: 'journal-article-editor/:articleId', element: <JournalArticleEditorPage /> },
      { path: 'bod/internal', element: <BodInternalPage /> },
      { path: 'bod/dispatched', element: <BodDispatchedPage /> },
      { path: 'bod/suspended', element: <BodSuspendedPage /> },
      { path: 'bod/internal/:jobId', element: <BodInternalJobPage /> },
      { path: 'bod/report', element: <BodCustomerReportPage /> },
      { path: 'bod/ignore-analysis-report', element: <BodIgnoreAnalysisReportPage /> },
      { path: 'post-production/web-pdf-processor', element: <PostProdGuard><PostProdWebPdfProcessor /></PostProdGuard> },
      { path: 'post-production/web-pdf-processor/:projectId', element: <PostProdGuard><PostProdWebPdfProcessor /></PostProdGuard> },
      { path: 'reports', element: <ReportsPage /> },
      { path: 'reports/schedule', element: <ScheduleReport /> },
      { path: 'reports/today-schedule', element: <TodaySchedule /> },
      { path: 'reports/project-schedule', element: <ProjectSchedule /> },
      { path: 'reports/my-work', element: <MyWorkReport /> },
      { path: 'reports/operations', element: <OperationsPage /> },

      // ── Review pages without fileId (legacy patterns) ───────────────────────
      { path: 'projects/:projectId/chapters/:chapterId/technical-review', element: <TechnicalReviewPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/structuring-review', element: <StructuringReviewPage /> },
      { path: 'projects/:projectId/chapters/:chapterId/reference-review', element: <ReferenceValidationReviewPage /> },
      {
        path: 'projects/:projectId/editorial',
        element: (
          <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_editorial_standards}>
            <EditorialStandardsPage />
          </RoleGuard>
        ),
      },
      { path: 'projects/:projectId/stylesheets', element: <EditorialRedirect tab="stylesheets" /> },
      { path: 'projects/:projectId/rules', element: <EditorialRedirect tab="rules" /> },
      { path: 'clients/:clientId/projects/:projectId/rules', element: <EditorialRedirect tab="rules" /> },
      { path: 'term-lists', element: <Navigate to="/settings/term-lists" replace /> },
      { path: 'projects/:projectId/term-lists', element: <EditorialRedirect tab="terms" /> },
      { path: 'clients/:clientId/projects/:projectId/term-lists', element: <EditorialRedirect tab="terms" /> },
      { path: 'projects/:projectId/image-review', element: <ImageReviewPage /> },
      // Open file locks: admins see all (with Force release), everyone else only their own.
      { path: 'file-locks', element: <ActiveLocksPage /> },

      // ── Settings: admin + manager only ───────────────────────────────────
      { path: 'settings', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><Settings /></RoleGuard> },
      { path: 'settings/users', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><UserManagement /></RoleGuard> },
      { path: 'settings/customers', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><CustomerManagement /></RoleGuard> },
      { path: 'settings/stages', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><StageManagement /></RoleGuard> },
      { path: 'settings/handback-checklists', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><HandbackChecklistSettings /></RoleGuard> },
      { path: 'settings/transition-notifications', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><StageTransitionNotifications /></RoleGuard> },
      { path: 'settings/roles', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><RolesManagement /></RoleGuard> },
      { path: 'settings/workflow', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><WorkflowManagement /></RoleGuard> },
      { path: 'settings/system', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><Placeholder title="System Settings" /></RoleGuard> },
      { path: 'settings/queues', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><QueueManagement /></RoleGuard> },
      { path: 'settings/term-lists', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><TermLibraryPage /></RoleGuard> },
      { path: 'settings/file-naming', element: <RoleGuard allowedRoles={ROLE_PERMISSIONS.access_settings}><FileNamingFormats /></RoleGuard> },
    ],
  },
])

registerRouterNavigate((to) => router.navigate(to))

export function AppRouter() {
  return (
    <Suspense fallback={<FullPageSpinner />}>
      <RouterProvider router={router} />
    </Suspense>
  )
}
