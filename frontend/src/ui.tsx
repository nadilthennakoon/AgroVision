import type { ReactNode } from 'react'
import { CircleAlert, ClipboardList, Leaf, LoaderCircle, Scan } from 'lucide-react'
import { Link } from 'react-router-dom'

export function Brand() {
  return <Link to="/" className="brand" aria-label="AgroVision home">
    <span className="brand-mark" aria-hidden="true"><Scan size={38} /><Leaf size={22} /></span>
    <span>Agro<span className="brand-accent">Vision</span></span>
  </Link>
}

export const percent = (value: number) => (value * 100).toFixed(1) + '%'
export const dateTime = (value: string) =>
  new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))

export function Heading({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="page-heading"><h1>{title}</h1>{children && <p>{children}</p>}</div>
}

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty"><ClipboardList size={36} aria-hidden="true" /><strong>{title}</strong><p>{children}</p></div>
}

export function ErrorNote({ message }: { message: string }) {
  return <div className="error-note" role="alert"><CircleAlert aria-hidden="true" size={20} /><span>{message}</span></div>
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return <div className="loading" role="status"><LoaderCircle size={18} aria-hidden="true" />{label}</div>
}

