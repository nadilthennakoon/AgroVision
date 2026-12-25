import { ArrowDown, ArrowRight, ArrowUp, Camera, ClipboardList, Leaf, MessageCircle, ScanLine, UserRoundCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Brand } from './ui'

const steps = [
  { title: 'Share a crop photo', Icon: Camera, text: 'Take a clear photo, name your crop and describe what you noticed.' },
  { title: 'An officer reviews your report', Icon: UserRoundCheck, text: 'An extension officer checks your photo and may ask for more details.' },
  { title: 'Get guidance', Icon: MessageCircle, text: 'Read your officer’s advice and reply to questions in your report.' },
]

export function Landing({ officer }: { officer: boolean }) {
  const action = officer ? { label: 'Review reports', path: '/incidents' } : { label: 'Report a crop issue', path: '/incidents/new' }
  return <>
    <section className="landing-hero" aria-labelledby="landing-title">
      <img className="hero-photo" src="/tomato-field.jpg" width="2060" height="763"
        alt="A farmer checking a tomato leaf in her field" fetchPriority="high" />
      <div className="hero-copy page-width">
        <h1 id="landing-title">Get help with a <span>crop problem.</span></h1>
        <p>Share a photo of your crop and get personalized guidance from an agricultural extension officer.</p>
        <div className="hero-actions">
          <Link className="button button-primary" to={action.path}>
            {officer ? <ClipboardList size={21} aria-hidden="true" /> : <Camera size={21} aria-hidden="true" />}{action.label}
          </Link>
          {!officer && <Link className="button button-outline" to="/incidents">
            <ClipboardList size={20} aria-hidden="true" />My reports
          </Link>}
        </div>
        <a className="text-link" href="#how-it-works"><ArrowDown size={17} aria-hidden="true" />See how it works</a>
      </div>
    </section>
    <section className="landing-process" id="how-it-works" aria-labelledby="process-title">
      <div className="page-width">
        <h2 id="process-title">From photo to guidance</h2>
        <ol className="process-steps">
          {steps.map(({ title, Icon, text }, index) => <li key={title}>
            <span className="step-icon"><Icon size={30} aria-hidden="true" /><span>{index + 1}</span></span>
            <h3>{title}</h3><p>{text}</p>
          </li>)}
        </ol>
        <div className="landing-tip">
          <span className="tip-icon" aria-hidden="true"><ScanLine size={38} /><Leaf size={19} /></span>
          <div><h3>Before you send a photo</h3><p>Use daylight and get close enough to show the affected part of the plant clearly.</p></div>
          <Link className="button button-outline" to={action.path}>{action.label}<ArrowRight size={17} aria-hidden="true" /></Link>
        </div>
      </div>
    </section>
  </>
}

export function LandingFooter({ officer }: { officer: boolean }) {
  return <footer className="landing-footer">
    <div className="page-width landing-footer-inner">
      <div>
        <Brand />
        <p>Crop support from agricultural extension officers.</p>
      </div>
      <nav aria-label="Footer navigation">
        <a href="#how-it-works">How it works</a>
        <Link to="/incidents">{officer ? 'Review reports' : 'Check your reports'}</Link>
        <a href="#top">Back to top <ArrowUp size={16} aria-hidden="true" /></a>
      </nav>
    </div>
  </footer>
}
