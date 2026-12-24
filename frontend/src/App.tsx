import { ArrowRight, Sprout } from 'lucide-react'
import { useLayoutEffect, useRef } from 'react'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { Landing, LandingFooter } from './Landing'
import { IncidentToolbar, Operations, useIncidentAccount } from './Operations'

export function App() {
  const { pathname } = useLocation()
  const account = useIncidentAccount()
  const user = account.session.isSuccess ? account.session.data : undefined
  const isHome = pathname === '/'
  const siteRef = useRef<HTMLDivElement>(null)
  const headerRef = useRef<HTMLElement>(null)
  useLayoutEffect(() => {
    const site = siteRef.current
    const header = headerRef.current
    if (!site || !header) return
    const updateOffset = () => site.style.setProperty('--header-offset', header.offsetHeight + 'px')
    updateOffset()
    const observer = new ResizeObserver(updateOffset)
    observer.observe(header)
    return () => observer.disconnect()
  }, [])
  return <div className="site" id="top" ref={siteRef}>
    <a href="#main" className="skip-link">Skip to content</a>
    <header className="site-header" ref={headerRef}>
      <div className="site-header-inner">
        <Link to="/" className="brand" aria-label="AgroVision home">
          <span className="brand-mark"><Sprout size={23} aria-hidden="true" /></span>AgroVision
        </Link>
        <nav aria-label="Main navigation" className="site-nav">
          {isHome && <a className="site-nav-link how-link" href="#how-it-works">How it works</a>}
          {user ? <IncidentToolbar account={account} /> : !/^\/incidents\/sign-(in|up)(\/|$)/.test(pathname) &&
            <Link className="button button-outline" to="/incidents/sign-in">Sign in <ArrowRight size={16} aria-hidden="true" /></Link>}
        </nav>
      </div>
    </header>
    <main id="main" className={isHome ? 'landing-main' : 'workspace'}>
      <Routes>
        <Route path="/" element={<Landing officer={user?.role === 'officer'} />} />
        <Route path="/incidents/*" element={<Operations account={account} />} />
        <Route path="/detection" element={<Navigate replace to="/incidents/new" />} />
        <Route path="*" element={<Navigate replace to="/" />} />
      </Routes>
    </main>
    {isHome && <LandingFooter officer={user?.role === 'officer'} />}
  </div>
}

