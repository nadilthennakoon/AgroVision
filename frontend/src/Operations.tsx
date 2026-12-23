import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ArrowRight, Bell, Check, ClipboardList, ImagePlus, Plus } from 'lucide-react'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import { request, RequestError, type Prediction } from './api'
import { dateTime, Empty, ErrorNote, Heading, Loading, percent } from './ui'
import './operations.css'

type Session = { id: string; name: string; role: 'farmer' | 'officer'; csrf: string; sandbox_demo: boolean }
type Incident = { id: string; crop: string; state: string; version: number; created_at: string; priority?: string | null }
type Draft = { summary: string; proposed_question: string | null; review_priority: string; mode: string }
type CaseDetail = Incident & {
  symptoms: string; location: string | null; attachments: string[]
  history: { kind: string; created_at: string }[]
  requests: { id: string; question: string; response: string | null; created_at: string }[]
  prediction_status: string | null; prediction: Prediction | null
  coordination_status: string | null; coordination: Draft | null
  verification: { decision: string; guidance: string; created_at: string } | null
}
type Notice = { id: string; incident_id: string; kind: string; created_at: string; seen: boolean }
type Command = { action: string; message?: string; request_id?: string; decision?: string }

const states: Record<string, string> = {
  submitted: 'Report received', assigned: 'Officer assigned', under_review: 'Under review',
  awaiting_farmer_information: 'Waiting for a reply', resolved: 'Guidance ready', rejected: 'Review complete', closed: 'Closed',
}
const events: Record<string, string> = {
  ...states, review_started: 'Officer started the review', information_requested: 'Officer asked a question',
  information_answered: 'Farmer replied', prediction_ready: 'Photo analysis ready', prediction_unavailable: 'Photo analysis unavailable',
  assignment_delayed: 'Officer assignment delayed', summary_ready: 'Review notes ready', summary_unavailable: 'Review notes unavailable',
}
const display = (event: string) => events[event] ?? event.replaceAll('_', ' ')
const sendJSON = (body: unknown, csrf?: string): RequestInit => ({
  method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json', ...(csrf ? { 'X-CSRF-Token': csrf } : {}) },
})

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return <section className="card report-panel"><h2>{title}</h2>{children}</section>
}

function Problem({ error }: { error: unknown }) {
  return error ? <ErrorNote message={error instanceof Error ? error.message : 'Something went wrong. Please try again.'} /> : null
}

function State({ value, farmer }: { value: string; farmer?: boolean }) {
  return <span className="report-state" data-state={value}>
    {farmer && value === 'awaiting_farmer_information' ? 'Your reply is needed' : display(value)}
  </span>
}

function destination(user: Session, from: string) {
  return user.role === 'officer' && from === '/incidents/new' ? '/incidents' : from
}

function Auth({ from }: { from: string }) {
  const queryClient = useQueryClient()
  const go = useNavigate()
  const [register, setRegister] = useState(false)
  const mutation = useMutation({
    mutationFn: (form: FormData) => request<Session>(register ? '/register' : '/session', sendJSON(Object.fromEntries(form))),
    onSuccess: user => {
      queryClient.setQueryData(['operations-session'], user)
      go(destination(user, from), { replace: true })
    },
  })
  return <div className="narrow-page auth-page">
    <Heading title={register ? 'Create a farmer account' : 'Sign in to AgroVision'}>
      {register ? 'Use the invite code from your extension officer.' : from === '/incidents/new'
        ? 'Sign in to send a photo and details to an extension officer.' : 'Open your reports, read updates, and reply to your officer.'}
    </Heading>
    <section className="card report-panel">
      <form className="report-form" onSubmit={event => { event.preventDefault(); mutation.mutate(new FormData(event.currentTarget)) }}>
        {register && <label>Your name<input name="name" autoComplete="name" required maxLength={80} /></label>}
        <label>Email<input name="email" type="email" autoComplete="username" required maxLength={254} /></label>
        <label>Password<input name="password" type="password" required minLength={register ? 12 : undefined}
          maxLength={128} autoComplete={register ? 'new-password' : 'current-password'} /></label>
        {register && <label>Invite code<input name="invite_code" required maxLength={128} /></label>}
        <Problem error={mutation.error} />
        <button className="button button-primary" disabled={mutation.isPending}>{register ? 'Create account' : 'Sign in'}</button>
      </form>
      <div className="auth-toggle">
        {register ? 'Already have an account?' : 'Have an invitation?'}
        <button className="text-link" type="button" disabled={mutation.isPending} onClick={() => { mutation.reset(); setRegister(!register) }}>
          {register ? 'Sign in instead' : 'Create a farmer account'}
        </button>
      </div>
    </section>
  </div>
}

function Queue({ user }: { user: Session }) {
  const [filter, setFilter] = useState('all')
  const [offset, setOffset] = useState(0)
  const farmer = user.role === 'farmer'
  const cases = useQuery({ queryKey: ['cases', user.id, offset],
    queryFn: () => request<{ items: Incident[]; has_more: boolean }>('/incidents?offset=' + offset), refetchInterval: 5000 })
  const rows = (cases.data?.items ?? []).filter(row => filter === 'all' || filter === row.state)
  if (!farmer) rows.sort((a, b) => Number(b.priority === 'needs_attention') - Number(a.priority === 'needs_attention'))
  return <>
    <div className="report-heading">
      <Heading title={farmer ? 'My reports' : 'Reports to review'}>
        {farmer ? 'Check progress, answer questions, and read advice from your extension officer.' : 'Review reports assigned to you and respond to farmers.'}
      </Heading>
      {farmer && <Link className="button button-primary" to="/incidents/new"><Plus size={19} aria-hidden="true" /> Report a crop issue</Link>}
    </div>
    <Panel title={farmer ? 'Your crop reports' : 'Assigned reports'}>
      {!farmer && <label className="report-filter">Status
        <select value={filter} onChange={event => setFilter(event.target.value)}>
          <option value="all">All statuses</option>{Object.entries(states).map(([state, label]) => <option value={state} key={state}>{label}</option>)}
        </select>
      </label>}
      <Problem error={cases.error} />
      {cases.isPending && <Loading label="Loading reports…" />}
      {cases.isSuccess && (rows.length ? <ul className="report-list">{rows.map(row => <li key={row.id}>
        <Link className="report-row" to={'/incidents/' + row.id}>
          <span className="report-row-text"><strong>{row.crop}</strong><small>{dateTime(row.created_at)}{row.priority === 'needs_attention' ? ' · Needs attention' : ''}</small></span>
          <State value={row.state} farmer={farmer} /><ArrowRight size={17} aria-hidden="true" />
        </Link>
      </li>)}</ul> : <Empty title={filter === 'all' ? 'No reports yet' : 'No matching reports'}>
        {filter !== 'all' ? 'Choose another status to see more reports.' : farmer ? 'After you report a crop issue, it will appear here.' : 'Reports assigned to you will appear here.'}
      </Empty>)}
      {(offset > 0 || cases.data?.has_more) && <div className="report-paging">
        <button className="button button-outline" disabled={!offset} onClick={() => setOffset(offset - 50)}>Previous</button>
        <button className="button button-outline" disabled={!cases.data?.has_more} onClick={() => setOffset(offset + 50)}>Next</button>
      </div>}
    </Panel>
  </>
}

const PHOTO_LIMIT = 8 * 1024 * 1024
const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']

export function photoError(file: File | undefined) {
  if (!file || !file.size) return 'Choose a photo of the affected plant.'
  if (!(file.type ? PHOTO_TYPES.includes(file.type) : /\.(jpe?g|png|webp)$/i.test(file.name))) {
    return 'Choose a JPEG, PNG, or WebP photo.'
  }
  return file.size > PHOTO_LIMIT ? 'Choose a photo smaller than 8 MB.' : ''
}

function Back({ label = 'Back to reports' }: { label?: string }) {
  return <Link to="/incidents" className="text-link report-back"><ArrowLeft size={17} aria-hidden="true" /> {label}</Link>
}

function NewIncident({ user }: { user: Session }) {
  const [consent, setConsent] = useState(false)
  const [photo, setPhoto] = useState<File>()
  const [preview, setPreview] = useState('')
  const [invalidImage, setInvalidImage] = useState('')
  const key = useRef('')
  const queryClient = useQueryClient()
  const go = useNavigate()
  useEffect(() => {
    if (!photo) {
      setPreview('')
      return
    }
    const url = URL.createObjectURL(photo)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [photo])

  const mutation = useMutation({
    mutationFn: ({ body, submissionKey }: { body: FormData; submissionKey: string }) => request<Incident>('/incidents', { body, method: 'POST',
      headers: { 'X-CSRF-Token': user.csrf, 'Idempotency-Key': submissionKey } }),
    onSuccess: record => { void queryClient.invalidateQueries({ queryKey: ['cases'] }); go('/incidents/' + record.id) },
  })

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const error = photoError(photo)
    setInvalidImage(error)
    if (error) return
    if (!key.current) key.current = crypto.randomUUID()
    mutation.mutate({ body: new FormData(event.currentTarget), submissionKey: key.current })
  }

  if (user.role !== 'farmer') return <Navigate to="/incidents" replace />
  return <div className="narrow-page">
    <Back />
    <Heading title="Report a crop issue">A photo and a short description help your extension officer understand what’s happening.</Heading>
    <form className="report-form report-submit" onSubmit={submit} onChange={() => { key.current = '' }}>
      <fieldset disabled={mutation.isPending} className="card report-panel">
        <legend className="visually-hidden">Photo and crop details</legend>
        <h2>Add a crop photo</h2>
        <label className="photo-picker">
          <input type="file" name="image" accept="image/jpeg,image/png,image/webp" aria-label="Crop photo" aria-describedby="photo-help"
            onChange={event => {
              const next = event.target.files?.[0]
              const error = next ? photoError(next) : ''
              setInvalidImage(error)
              setPhoto(error ? undefined : next)
              if (error) event.target.value = ''
            }} />
          {preview ? <img src={preview} alt="Selected crop photo" /> : <ImagePlus size={28} aria-hidden="true" />}
          <span><strong>{preview ? 'Change photo' : 'Take or choose a photo'}</strong>{photo && <small>{photo.name}</small>}</span>
        </label>
        <p className="field-help" id="photo-help">Photograph the affected part in good light. Use JPEG, PNG, or WebP up to 8 MB.</p>
        {invalidImage && <ErrorNote message={invalidImage} />}
        <hr />
        <h2>Tell us what you noticed</h2>
        <label>Crop<input name="crop" placeholder="For example, tomato" required maxLength={80} /></label>
        <label>What’s happening?<textarea name="symptoms" placeholder="For example, yellow spots appeared on the lower leaves three days ago." required maxLength={2500} rows={4} /></label>
        <label className="report-check"><input name="consent" type="checkbox" value="true" checked={consent}
          onChange={event => setConsent(event.target.checked)} /> Include a general location with my report</label>
        {consent && <label>General location<input name="location" maxLength={120} placeholder="District or region" /></label>}
        {user.sandbox_demo && <label className="report-check"><input name="sandbox_demo" type="checkbox" value="true" /> Send a sandbox assignment email for this test report</label>}
      </fieldset>
      <p className="field-help">You can check for updates and answer any questions in My reports.</p>
      <Problem error={mutation.error} />
      <button className="button button-primary" disabled={mutation.isPending}>{mutation.isPending ? 'Sending report…' : 'Send report'}<ArrowRight size={17} aria-hidden="true" /></button>
    </form>
  </div>
}

function MessageForm({ label, action, draft, busy, onSend }: {
  label: string; action: string; draft?: string; busy: boolean; onSend: (value: string) => void
}) {
  const [message, setMessage] = useState(draft ?? '')
  return <form className="report-form" onSubmit={event => { event.preventDefault(); if (message.trim()) onSend(message.trim()) }}>
    <label>{label}<textarea value={message} onChange={event => setMessage(event.target.value)} rows={3} required maxLength={2500} /></label>
    <button className="button button-primary" disabled={busy || !message.trim()}>{action}</button>
  </form>
}

function OfficerActions({ data, send, busy }: { data: CaseDetail; send: (command: Command) => void; busy: boolean }) {
  const [draft, setDraft] = useState('')
  const [decision, setDecision] = useState('verified')
  if (data.state === 'assigned') return <button className="button button-primary" disabled={busy} onClick={() => send({ action: 'start' })}>Start review</button>
  if (data.state === 'resolved' || data.state === 'rejected') return <button className="button button-outline" disabled={busy} onClick={() => send({ action: 'close' })}>Close report</button>
  if (data.state !== 'under_review') return <p>{data.state === 'awaiting_farmer_information' ? 'Waiting for the farmer’s reply.' : 'This report is closed.'}</p>
  return <div className="review-actions">
    <div>
      <h3>Ask a follow-up question</h3>
      {data.coordination?.proposed_question && <div className="report-note">
        <p>{data.coordination.proposed_question}</p>
        <button className="text-link" onClick={() => setDraft(data.coordination?.proposed_question ?? '')}>Use suggested question</button>
      </div>}
      <MessageForm key={draft} label="Question for the farmer" action="Send question" draft={draft} busy={busy} onSend={message => send({ action: 'request', message })} />
    </div>
    <div>
      <h3>Finish the review</h3>
      <label className="report-filter">Outcome<select value={decision} onChange={event => setDecision(event.target.value)}>
        <option value="verified">Publish guidance</option><option value="rejected">Close with an explanation</option>
      </select></label>
      <MessageForm label="Guidance or explanation for the farmer" action="Publish decision" busy={busy} onSend={message => send({ action: 'resolve', decision, message })} />
    </div>
  </div>
}

function Case({ user }: { user: Session }) {
  const { id } = useParams()
  const queryClient = useQueryClient()
  const farmer = user.role === 'farmer'
  const { data, error, isPending } = useQuery({ queryKey: ['case', user.id, id],
    queryFn: () => request<CaseDetail>('/incidents/' + id), refetchInterval: 4000 })
  const mutation = useMutation({
    mutationFn: (command: Command) => request('/incidents/' + id + '/actions', sendJSON({ ...command, version: data?.version }, user.csrf)),
    onSettled: async () => {
      await Promise.all([queryClient.invalidateQueries({ queryKey: ['case', user.id, id] }),
        queryClient.invalidateQueries({ queryKey: ['cases'] }), queryClient.invalidateQueries({ queryKey: ['notices'] })])
    },
  })
  if (!data) return <><Back /><Problem error={error} />{isPending && <Loading label="Loading your report…" />}</>
  const next = data.state === 'submitted' ? 'We received your report. An extension officer will be assigned to review it.'
    : data.state === 'assigned' || data.state === 'under_review' ? 'Your extension officer is reviewing what you shared.'
    : data.state === 'awaiting_farmer_information' ? 'Reply to your officer’s question so they can continue the review.'
    : 'The officer’s response is ready below.'
  return <>
    <Back />
    <div className="report-heading">
      <Heading title={data.crop + ' report'}>Sent {dateTime(data.created_at)}</Heading>
      <State value={data.state} farmer={farmer} />
    </div>
    <Problem error={error} />
    <div className="report-detail">
      <div className="report-stack">
        {farmer && <Panel title="What happens next"><p>{next}</p></Panel>}
        {data.verification && <Panel title="Officer response"><p className="officer-guidance">{data.verification.guidance}</p></Panel>}
        {data.requests.length > 0 && <Panel title={farmer ? 'Messages with your officer' : 'Questions and replies'}>{data.requests.map(item => <div key={item.id} className="report-note">
          <strong>{item.question}</strong><small>{dateTime(item.created_at)}</small>
          {item.response ? <p>{item.response}</p> : farmer && data.state === 'awaiting_farmer_information' && <>
            <Problem error={mutation.error} />
            <MessageForm label="Your reply" action="Send reply" busy={mutation.isPending}
              onSend={message => mutation.mutate({ action: 'reply', request_id: item.id, message })} />
          </>}
        </div>)}</Panel>}
        {!farmer && <Panel title="Review this report"><Problem error={mutation.error} />
          <OfficerActions key={data.id + '-' + data.state} data={data} send={mutation.mutate} busy={mutation.isPending} />
        </Panel>}
        <Panel title="What was reported">
          <p>{data.symptoms}</p>
          {data.location && <p className="field-help">Shared location · {data.location}</p>}
          {data.attachments.map(attachment => <img className="report-photo" key={attachment}
            src={'/api/v1/incidents/' + data.id + '/attachments/' + attachment} alt="Crop photo supplied for this case" />)}
        </Panel>
      </div>
      <div className="report-stack">
        <Panel title="Report progress">
          <ol className="report-timeline">{data.history.map((event, i) => <li key={event.created_at + '-' + i}>
            <span className="timeline-dot"><Check size={13} aria-hidden="true" /></span>
            <div><strong>{display(event.kind)}</strong><time dateTime={event.created_at}>{dateTime(event.created_at)}</time></div>
          </li>)}</ol>
        </Panel>
        {!farmer && <Panel title="Review notes">
          {data.coordination ? <><p>{data.coordination.summary}</p>
            <small className="field-help">{data.coordination.review_priority === 'needs_attention' ? 'Needs attention' : 'Standard review'}
              {data.coordination.mode === 'local' && ' · Local simulation'}</small></>
            : <p>{data.coordination_status === 'pending' ? 'Review notes are pending.' : 'Review notes are unavailable. Continue with manual review.'}</p>}
          <details className="report-analysis">
            <summary>Provisional photo analysis</summary>
            {data.prediction ? <>
              <p className="field-help">Use these estimates alongside the photo and your own review.</p>
              <ul>{data.prediction.top_k.map(result => <li key={result.class_id}><span>{result.crop} · {result.condition}</span><strong>{percent(result.score)}</strong></li>)}</ul>
            </> : <p className="field-help">{data.prediction_status === 'pending' ? 'Photo analysis is pending.' : 'Photo analysis is unavailable.'}</p>}
          </details>
        </Panel>}
      </div>
    </div>
  </>
}

function Notices({ user }: { user: Session }) {
  const cache = useQueryClient()
  const query = useQuery({ queryKey: ['notices', user.id], queryFn: () => request<{ items: Notice[] }>('/notifications'), refetchInterval: 5000 })
  const mark = useMutation({
    mutationFn: (id: string) => request('/notifications/' + id + '/read', { method: 'POST', headers: { 'X-CSRF-Token': user.csrf } }),
    onSuccess: () => cache.invalidateQueries({ queryKey: ['notices', user.id] }),
  })
  return <>
    <Back /><Heading title="Updates">New questions and responses on your reports.</Heading>
    <Panel title="Recent updates">
      <Problem error={query.error || mark.error} />{query.isPending && <Loading label="Loading updates…" />}
      {query.isSuccess && (query.data.items.length ? <ul className="report-list report-notices">{query.data.items.map(item => <li key={item.id}>
        <Link className="report-row" to={'/incidents/' + item.incident_id}>
          <span className="report-row-text"><strong>{display(item.kind)}</strong><small>{dateTime(item.created_at)}</small></span>
          <ArrowRight size={17} aria-hidden="true" />
        </Link>
        {!item.seen && <button className="text-link" disabled={mark.isPending} onClick={() => mark.mutate(item.id)}>Mark as read</button>}
      </li>)}</ul> : <Empty title="No updates yet">Questions and decisions from your reports will appear here.</Empty>)}
    </Panel>
  </>
}

export function useIncidentAccount() {
  const cache = useQueryClient()
  const go = useNavigate()
  const session = useQuery({ queryKey: ['operations-session'], staleTime: 0, refetchOnWindowFocus: true,
    queryFn: async () => {
      try { return await request<Session>('/session') }
      catch (error) { if (error instanceof RequestError && error.status === 401) return null; throw error }
    } })
  const logout = useMutation({ mutationFn: () => request('/session', { method: 'DELETE', headers: { 'X-CSRF-Token': session.data?.csrf ?? '' } }),
    onSuccess: () => {
      for (const key of ['cases', 'case', 'notices']) cache.removeQueries({ queryKey: [key] })
      cache.setQueryData(['operations-session'], null)
      go('/', { replace: true })
    } })
  return { session, logout }
}

type IncidentAccount = ReturnType<typeof useIncidentAccount>

export function IncidentToolbar({ account: { session, logout } }: { account: IncidentAccount }) {
  if (!session.data) return null
  return <>
    <NavLink end className="site-nav-link" to="/incidents"><ClipboardList size={17} aria-hidden="true" />{session.data.role === 'farmer' ? 'My reports' : 'Review reports'}</NavLink>
    <NavLink className="site-nav-link" to="/incidents/notifications"><Bell size={17} aria-hidden="true" />Updates</NavLink>
    <button className="site-nav-link" disabled={logout.isPending} onClick={() => logout.mutate()}>Sign out</button>
  </>
}

export function Operations({ account: { session, logout } }: { account: IncidentAccount }) {
  const location = useLocation()
  const user = session.data
  const from = typeof location.state?.from === 'string' && /^\/incidents\/(new|notifications|[\da-f-]{36})$/i.test(location.state.from)
    ? location.state.from : '/incidents'
  const signIn = <Navigate to="/incidents/sign-in" replace state={{ from: location.pathname }} />
  if (session.isPending) return <Loading label="Checking your session…" />
  if (session.isError) return <div className="report-stack"><Problem error={session.error} />
    <div><button className="button button-outline" onClick={() => void session.refetch()}>Try again</button></div></div>
  return <>
    <Problem error={logout.error} />
    <Routes>
      <Route index element={user ? <Queue key={user.id} user={user} /> : signIn} />
      <Route path="sign-in" element={user ? <Navigate to={destination(user, from)} replace /> : <Auth from={from} />} />
      <Route path="new" element={user ? <NewIncident user={user} /> : signIn} />
      <Route path="notifications" element={user ? <Notices user={user} /> : signIn} />
      <Route path=":id" element={user ? <Case key={location.pathname} user={user} /> : signIn} />
      <Route path="*" element={<Navigate to="/incidents" replace />} />
    </Routes>
  </>
}

