import { ArrowDown, ArrowRight, ArrowUp, Camera, ClipboardCheck, MessageCircle, Sprout } from 'lucide-react'
import { Link } from 'react-router-dom'

const steps = [
  { title: 'Tell us what you see', Icon: Camera, text: 'Add a clear photo, name the crop, and tell us what changed and when you first noticed it.' },
  { title: 'An officer reviews your report', Icon: ClipboardCheck, text: 'An agricultural extension officer checks your report and may ask for more details or another photo.' },
  { title: 'Get guidance you can follow', Icon: MessageCircle, text: 'Read the officer’s advice and reply to questions from the same report. You can come back to check its progress.' },
]

export function Landing({ officer }: { officer: boolean }) {
  const action = officer ? { label: 'Review reports', path: '/incidents' } : { label: 'Report a crop issue', path: '/incidents/new' }
  return <>
    <section className="landing-hero page-width" aria-labelledby="landing-title">
      <div className="hero-copy">
        <h1 id="landing-title">Get help with a <em>crop problem.</em></h1>
        <p>Spots, wilting, or leaves changing color? Send a photo and a few details to an agricultural extension officer. Follow their guidance here.</p>
        <div className="hero-actions">
          <Link className="button button-primary" to={action.path}>{action.label}<ArrowRight size={19} aria-hidden="true" /></Link>
          <a className="text-link" href="#how-it-works">See how it works <ArrowDown size={16} aria-hidden="true" /></a>
        </div>
        <p className="hero-note">Already sent a report? <Link to="/incidents">Check your reports</Link></p>
      </div>
      <img className="hero-photo" src="/farmer-checking-crop.jpg" width="1254" height="1254"
        alt="A farmer checking a tomato leaf in her field" fetchPriority="high" />
    </section>
    <section className="landing-process" id="how-it-works" aria-labelledby="process-title">
      <div className="page-width">
        <h2 id="process-title">From photo to guidance</h2>
        <ol className="process-steps">
          {steps.map(({ title, Icon, text }) => <li key={title}>
            <span className="step-icon"><Icon size={24} aria-hidden="true" /></span>
            <h3>{title}</h3><p>{text}</p>
          </li>)}
        </ol>
        <div className="landing-tip">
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
        <Link to="/" className="brand" aria-label="AgroVision home">
          <span className="brand-mark"><Sprout size={23} aria-hidden="true" /></span>AgroVision
        </Link>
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
