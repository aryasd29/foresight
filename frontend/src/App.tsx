import { useEffect } from 'react'
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { Feedback } from './components/layout/Feedback'
import { HelpDialog } from './components/layout/Help'
import { SearchPalette } from './components/layout/Search'
import { useShortcuts } from './components/layout/Shortcuts'
import { GlobalNav } from './components/layout/GlobalNav'
import { LocalNav } from './components/layout/LocalNav'
import { homeFor } from './components/layout/nav'
import { Logo } from './components/ui/Logo'
import { AppCrashed, ErrorBoundary, PageCrashed } from './components/ui/ErrorBoundary'
import { Drawer } from './components/ui/Overlay'
import { ChatDrawer } from './features/assistant/ChatDrawer'
import { LoginPage } from './features/auth/LoginPage'
import { JoinPage, PasswordDialog, ResetPage, SignedInLink } from './features/auth/AccountPages'
import { CarsPage } from './features/cars/CarsPage'
import { DealershipPage } from './features/dealership/DealershipPage'
import { CompareDialog } from './features/compare/CompareDialog'
import { InsightsPage } from './features/insights/InsightsPage'
import { JobDrawer } from './features/job/JobDrawer'
import { OptimiseDialog } from './features/optimise/OptimiseDialog'
import { MyDayPage } from './features/myday/MyDayPage'
import { PeoplePage } from './features/people/PeoplePage'
import { ReportDialog } from './features/report/ReportDialog'
import { SetupPage } from './features/setup/SetupPage'
import { ActivityList } from './features/today/ActivityFeed'
import { TodayPage } from './features/today/TodayPage'
import { WorkshopPage } from './features/workshop/WorkshopPage'
import { AuthProvider, useAuth } from './state/AuthContext'
import { LaneProvider, useLane } from './state/LaneContext'
import type { Permission } from './types'

const TITLES: Record<string, string> = { '/': 'Today', '/my-day': 'My day', '/cars': 'Cars', '/workshop': 'Workshop', '/insights': 'Insights', '/setup': 'Setup', '/dealership': 'Dealership', '/people': 'People' }

function Panels() {
  const { panel, close, state } = useLane()
  if (!panel || !state) return null
  switch (panel.kind) {
    case 'job': return <JobDrawer id={panel.id} />
    case 'chat': return <ChatDrawer />
    case 'activity': return <Drawer title="Activity today" onClose={close}><ActivityList log={state.log} /></Drawer>
    case 'report': return <ReportDialog preset={panel.preset} />
    case 'compare': return <CompareDialog />
    case 'optimise': return <OptimiseDialog />
    case 'help': return <HelpDialog />
    case 'search': return <SearchPalette />
    case 'password': return <PasswordDialog />
  }
}

/** A drawer or dialog that fails to draw closes cleanly instead of taking the page with it. */
function SafePanels() {
  const { panel, close } = useLane()
  return (
    <ErrorBoundary where={`The ${panel?.kind ?? ''} panel`} resetKey={panel}
      fallback={error => (
        <Drawer title="This panel couldn't be shown" onClose={close}
          footer={<button className="btn btn-primary" onClick={close}>Close</button>}>
          <p>Something went wrong while drawing it. Nothing was changed.</p>
          <p className="muted">{error.message}</p>
        </Drawer>
      )}>
      <Panels />
    </ErrorBoundary>
  )
}

function Boot() {
  const { bootError, retry } = useLane()
  return (
    <div className="boot">
      <div className="boot-card">
        <h1 className="boot-brand"><Logo /><span className="wordmark">Foresight</span></h1>
        {bootError ? (
          <>
            <p>{bootError}</p>
            <p className="muted">Start the server with <code>docker compose up</code>, or from the backend folder with <code>uvicorn app.main:app --port 8000</code>, then try again.</p>
            <button className="btn btn-primary" onClick={retry}>Try again</button>
          </>
        ) : <p className="muted">Loading…</p>}
      </div>
    </div>
  )
}

function NotFound() {
  const home = homeFor(useAuth().can)
  return (
    <div className="page">
      <header className="page-head"><h1>Page not found</h1><p>There is no page at this address.</p></header>
      <p><Link className="btn btn-primary" to={home.to}>Back to {home.label}</Link></p>
    </div>
  )
}

/** A page this person's role can't open takes them to their own first page. It happens when someone signs out on
 *  one page and a person with another role signs in: the address is still the first person's. */
function Guard({ need, children }: { need: Permission; children: JSX.Element }) {
  const { can } = useAuth()
  return can(need) ? children : <Navigate to={homeFor(can).to} replace />
}

function Shell() {
  const { state } = useLane()
  const { session, can } = useAuth()
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const home = homeFor(can)
  useShortcuts()
  useEffect(() => { document.title = `${TITLES[pathname] ?? 'Not found'} | Foresight`; window.scrollTo(0, 0) }, [pathname])
  if (!state) return <Boot />
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <div className="appbar">
        <GlobalNav />
        <LocalNav />
      </div>
      <main id="main" className="main">
        <ErrorBoundary where={`The ${TITLES[pathname] ?? ''} page`} resetKey={pathname}
          fallback={(error, reset) => <PageCrashed error={error} reset={reset} home={home.label} onHome={() => { reset(); navigate(home.to) }} />}>
          <Routes>
            <Route path="/" element={can('view_all') ? <TodayPage /> : <Navigate to={home.to} replace />} />
            <Route path="/my-day" element={session?.user.tech_id || !can('view_all') ? <MyDayPage /> : <Navigate to="/" replace />} />
            <Route path="/cars" element={<Guard need="view_all"><CarsPage /></Guard>} />
            <Route path="/workshop" element={<Guard need="view_all"><WorkshopPage /></Guard>} />
            <Route path="/insights" element={<Guard need="view_all"><InsightsPage /></Guard>} />
            <Route path="/setup" element={<Guard need="setup"><SetupPage /></Guard>} />
            <Route path="/dealership" element={<Guard need="dealership"><DealershipPage /></Guard>} />
            <Route path="/people" element={<Guard need="users"><PeoplePage /></Guard>} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </ErrorBoundary>
      </main>
      <SafePanels />
    </>
  )
}

function Gate() {
  const { session, checking } = useAuth()
  const { pathname } = useLocation()
  const link = pathname.match(/^\/(join|reset)\/([^/]+)$/)
  if (checking) return <div className="boot"><div className="boot-card"><h1 className="boot-brand"><Logo /><span className="wordmark">Foresight</span></h1><p className="muted">Checking your sign-in…</p></div></div>
  if (link && session) return <SignedInLink />
  if (link) return link[1] === 'join' ? <JoinPage code={link[2]} /> : <ResetPage code={link[2]} />
  if (!session) return <LoginPage />
  // a fresh lane state (and chat) for each person who signs in, and each workshop an admin opens
  return (
    <LaneProvider key={`${session.user.id} ${session.store.id}`}>
      <Shell />
      <Feedback />
    </LaneProvider>
  )
}

export default function App() {
  return (
    <ErrorBoundary where="Foresight" fallback={error => <AppCrashed error={error} />}>
      <BrowserRouter>
        <AuthProvider>
          <Gate />
        </AuthProvider>
      </BrowserRouter>
    </ErrorBoundary>
  )
}
