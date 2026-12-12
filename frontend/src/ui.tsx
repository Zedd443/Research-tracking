import { type ReactNode, useEffect, useRef } from 'react'
import { AlertCircle, LoaderCircle, X } from 'lucide-react'

export function PageTitle({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return <header className="page-title"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{actions && <div className="actions">{actions}</div>}</header>
}

export function Loading() {
  return <div className="loading" role="status"><LoaderCircle size={18} className="spin" /> Loading…</div>
}

export function Failure({ error }: { error: unknown }) {
  if (!error) return null
  return <div className="notice error" role="alert"><AlertCircle size={18} /><span>{error instanceof Error ? error.message : 'Something went wrong.'}</span></div>
}

export function Notice({ children }: { children: ReactNode }) {
  return <div className="notice" role="status">{children}</div>
}

export function Dialog({ title, children, close }: { title: string; children: ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = ref.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog ref={ref} className="dialog" onCancel={event => { event.preventDefault(); close() }} aria-label={title}>
    <header><h2>{title}</h2><button className="icon-button" title="Close dialog" aria-label="Close dialog" onClick={close}><X size={18} /></button></header>
    {children}
  </dialog>
}

export function Impact({ label }: { label: string }) {
  return <span className={'pill impact ' + label.toLowerCase().replace(' ', '-')} title="OpenAlex normalized citation performance">{label}</span>
}

export function External({ href, children, className = 'button' }: { href: string; children: ReactNode; className?: string }) {
  return <a href={href} target="_blank" rel="noopener noreferrer" className={className}>{children}</a>
}
