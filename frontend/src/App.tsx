import { useEffect } from 'react'
import { AppRouter } from '@/routes'
import { useThemeStore } from '@/store/useThemeStore'
import { applyTheme } from '@/theme/applyTheme'
import { ToastContainer } from '@/components/ui/Toast'
import { useSessionBootstrap } from '@/features/session/useSessionBootstrap'
import { BackgroundSpellCheckRoot } from '@/features/language_edit/BackgroundSpellCheckOverlay'
import { PlanEmailApprovalHost } from '@/components/projects/PlanEmailApprovalModal'

function AppWithSession() {
  const sessionQuery = useSessionBootstrap()

  return <AppRouter />
}

function App() {
  const { theme } = useThemeStore()

  useEffect(() => {
    applyTheme(theme)
  }, [theme])

  return (
    <>
      <AppWithSession />
      <ToastContainer />
      {/* Background Spell Check notifications. Mounted once at the
          root so an analyze started on one page continues to update
          its notification card while the reviewer navigates away. */}
      <BackgroundSpellCheckRoot />
      {/* Plan email drafts (launch / batch / plan updated) wait here for Approve & send. */}
      <PlanEmailApprovalHost />
    </>
  )
}

export default App
