import { LogIn, Menu, X } from 'lucide-react'
import { useLayoutEffect, useRef, useState } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { Brand } from './ui'
import { Landing, LandingFooter } from './Landing'
import { IncidentToolbar, Operations, useIncidentAccount } from './Operations'

export function App() {
  const { pathname } = useLocation()
  const account = useIncidentAccount()
  const user = account.session.isSuccess ? account.session.data : undefined
  const isHome = pathname === '/'
  const isAuth = /^\/incidents\/sign-(in|up)(\/|$)/.test(pathname)
  const [menuOpen, setMenuOpen] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    setMenuOpen(false)
    window.scrollTo(0, 0)
  }, [pathname])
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
    <header className="site-header" ref={headerRef}
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) setMenuOpen(false)
      }}
      onKeyDown={event => {
        if (event.key === 'Escape' && menuOpen) {
          setMenuOpen(false)
          menuButton.current?.focus()
        }
      }}>
      <div className="site-header-inner">
        <Brand />
        <button className="menu-toggle" ref={menuButton} aria-label="Navigation menu"
          aria-expanded={menuOpen} aria-controls="main-nav" onClick={() => setMenuOpen(open => !open)}>
          {menuOpen ? <X /> : <Menu />}
        </button>
        <nav id="main-nav" aria-label="Main navigation" className="site-nav" data-open={menuOpen}
          onClick={() => setMenuOpen(false)}>
          <NavLink end to="/" className="site-nav-link">Home</NavLink>
          {isHome && <a className="site-nav-link" href="#how-it-works">How it works</a>}
          {user ? <IncidentToolbar account={account} /> : !isAuth &&
            <Link className="site-nav-link" to="/incidents">My reports</Link>}
        </nav>
        {!user && !isAuth && <Link className="button button-primary sign-in" to="/incidents/sign-in">
          <LogIn size={17} aria-hidden="true" />Sign in
        </Link>}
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

