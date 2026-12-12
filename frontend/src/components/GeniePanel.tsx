import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { AssistantCard, AssistantChart, AssistantContext, RegexGeneration } from '../api/types'
import { ORG_CODE } from '../organization'
import { BrandMark } from './BrandMark'
import { Icon } from './Icon'

type Message = {
  id: string
  role: 'assistant' | 'user'
  text: string
  regex?: string
  matching?: string[]
  failing?: { value: string; why: string }[]
  people?: string[] // customer IDs a customer answer was about
  context?: AssistantContext // what a follow-up to this answer may refer to
  suggestions?: string[] // next questions offered as buttons
  chart?: AssistantChart // bars for a breakdown answer
  source?: string // where the customer data came from
  card?: AssistantCard // a customer briefing or data summary
  open?: 'page' | 'ask' // clicking a customer ID opens their page, or asks about them here (before matching)
  question?: string // what was asked
  error?: boolean
}

// customers: questions about this bank's customers, answered from Lumina's own data by the model on our servers.
// regex: the regex writer. Chats saved before modes existed are regex chats.
type Mode = 'customers' | 'regex'
type Conversation = { id: string; title: string; messages: Message[]; updatedAt: number; mode?: Mode }

const HISTORY_KEY = `lumina-genie-history-v1:${ORG_CODE ?? 'default'}`
const WELCOME: Message = {
  id: 'welcome',
  role: 'assistant',
  text: 'Describe any value format and I will write a regex for it. For example: an Indian mobile number with +91, a PAN, a 6-digit PIN code, or an office or home address line. Ask a follow-up to refine the last regex.',
}

const CUSTOMER_WELCOME: Message = {
  id: 'welcome',
  role: 'assistant',
  text: 'Ask about any customer in Lumina: who they are, their golden record, trust score, KYC and consent, open complaints, or what to know before a call. Answers come only from our own data, and nothing leaves our servers.',
}
const welcomeFor = (mode: Mode) => (mode === 'customers' ? CUSTOMER_WELCOME : WELCOME)
const modeOf = (chat?: Conversation): Mode => chat?.mode ?? 'regex'

function restoreConversations(): Conversation[] {
  try {
    const stored = sessionStorage.getItem(HISTORY_KEY)
    if (!stored) return [{ id: 'chat-start', title: 'New chat', messages: [WELCOME], updatedAt: Date.now() }]
    const history = JSON.parse(stored) as Conversation[] | Message[]
    if (!Array.isArray(history) || !history.length) return [{ id: 'chat-start', title: 'New chat', messages: [WELCOME], updatedAt: Date.now() }]
    if ('messages' in history[0]) return history as Conversation[]
    // Keep a conversation saved by the first panel version when upgrading.
    return [{ id: 'chat-start', title: 'Previous chat', messages: history as Message[], updatedAt: Date.now() }]
  } catch {
    return [{ id: 'chat-start', title: 'New chat', messages: [WELCOME], updatedAt: Date.now() }]
  }
}

function localReply(prompt: string): string | null {
  const text = prompt.trim().toLowerCase()
  if (/^(hi|hello|hey|good morning|good afternoon|good evening)[!. ]*$/.test(text)) {
    return 'Hello! Describe a value format, like "Indian mobile with +91" or "home address line", and I will write the regex.'
  }
  if (/^(what can you do|what do you do|how can you help|what are your capabilities|help)\??$/.test(text)) {
    return 'I write and explain regular expressions for any value format: phone numbers (+91), PAN, Aadhaar, email, PIN code, IFSC, GSTIN, dates, names, home or office addresses and more. Each regex is checked and comes with passing and failing examples. I don’t apply rules; a data steward does that in Data quality → Column rules.'
  }
  return null
}

function replyFor(result: RegexGeneration) {
  return result.explanation || (result.pattern ? 'Here is a regex for that format.' : 'Describe the value format you need.')
}

// Any screen can open the Lumi AI panel, e.g. the rule dialog when someone needs a new regex.
const OPEN_EVENT = 'lumina:open-genie'
export const openGenie = () => window.dispatchEvent(new Event(OPEN_EVENT))
export const onOpenGenie = (open: () => void) => {
  window.addEventListener(OPEN_EVENT, open)
  return () => window.removeEventListener(OPEN_EVENT, open)
}

export function GeniePanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [conversations, setConversations] = useState<Conversation[]>(restoreConversations)
  const [mode, setMode] = useState<Mode>('customers')
  const [modelUp, setModelUp] = useState<boolean | null>(null) // null: not checked yet
  const [activeChat, setActiveChat] = useState(() => `chat-${Date.now()}`)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [historySearch, setHistorySearch] = useState('')
  const [prompt, setPrompt] = useState('')
  const [busy, setBusy] = useState(false)
  const [live, setLive] = useState<{ text: string; status: string } | null>(null) // the answer being streamed
  const stopRef = useRef<AbortController | null>(null)
  const bottom = useRef<HTMLDivElement>(null)
  const historyRef = useRef<HTMLDivElement>(null)
  const historyButton = useRef<HTMLButtonElement>(null)

  // A click anywhere outside the history list (or its button) closes it.
  useEffect(() => {
    if (!historyOpen) return
    const onDown = (event: PointerEvent) => {
      const target = event.target as Node
      if (historyRef.current?.contains(target) || historyButton.current?.contains(target)) return
      setHistoryOpen(false)
      setHistorySearch('')
    }
    document.addEventListener('pointerdown', onDown)
    return () => document.removeEventListener('pointerdown', onDown)
  }, [historyOpen])

  useEffect(() => {
    try {
      sessionStorage.setItem(HISTORY_KEY, JSON.stringify(conversations.map((chat) => ({ ...chat, messages: chat.messages.slice(-80) }))))
    } catch { /* A full or unavailable session store should not block chat. */ }
  }, [conversations])

  // Opening the panel in Customers mode starts the model reading its instructions while the question is typed.
  useEffect(() => {
    if (open && mode === 'customers') api.assistantWarm().catch(() => { /* only a speed-up */ })
    if (open) api.assistantStatus().then((got) => setModelUp(got.model)).catch(() => setModelUp(null))
  }, [open, mode])

  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  const messages = conversations.find((chat) => chat.id === activeChat)?.messages ?? [welcomeFor(mode)]
  const chatsHere = conversations.filter((chat) => modeOf(chat) === mode && chat.messages.length > 1)
  // Search the saved chats of this mode by title and by anything asked or answered in them.
  const needle = historySearch.trim().toLowerCase()
  const foundChats = !needle ? chatsHere.map((chat) => ({ chat, hit: '', at: '' })) : chatsHere.flatMap((chat) => {
    const message = chat.messages.find((m) => m.id !== 'welcome' && m.text.toLowerCase().includes(needle))
    if (message) return [{ chat, hit: message.text, at: message.id }]
    return chat.title.toLowerCase().includes(needle) ? [{ chat, hit: '', at: '' }] : []
  })
  // The last 3 different questions asked in this mode (newest first), each with the chat that holds its answer.
  const recentQuestions: { text: string; chat: string; at: string }[] = []
  for (const chat of [...chatsHere].sort((a, b) => b.updatedAt - a.updatedAt)) {
    for (const message of [...chat.messages].reverse()) {
      if (recentQuestions.length >= 3) break
      if (message.role !== 'user') continue
      if (recentQuestions.some((q) => q.text.toLowerCase() === message.text.toLowerCase())) continue
      recentQuestions.push({ text: message.text, chat: chat.id, at: message.id })
    }
  }
  // Opens a saved chat; with a message, scrolls to it and highlights it for a moment (a search hit or a recent
  // question), instead of jumping to the end of the chat.
  const [focus, setFocus] = useState<string | null>(null)
  const focusRef = useRef<string | null>(null)
  focusRef.current = focus
  const openChat = (id: string, at = '') => {
    setActiveChat(id)
    setHistoryOpen(false)
    setHistorySearch('')
    setFocus(at || null)
  }
  useEffect(() => {
    if (!focus) return
    const found = document.getElementById(`genie-msg-${focus}`)
    found?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    const done = window.setTimeout(() => setFocus(null), 2500)
    return () => window.clearTimeout(done)
  }, [focus, activeChat])

  useEffect(() => {
    if (focusRef.current) return // a chat opened at a found message stays there
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, busy, live])

  const add = (message: Omit<Message, 'id'>) => {
    const nextMessage = { ...message, id: `${Date.now()}-${Math.random()}` }
    setConversations((old) => {
      const current = old.find((chat) => chat.id === activeChat)
      const updated: Conversation = {
        id: activeChat,
        title: (current?.title ?? 'New chat') === 'New chat' && message.role === 'user' ? message.text.slice(0, 42) : current?.title ?? 'New chat',
        messages: [...(current?.messages ?? [welcomeFor(mode)]), nextMessage],
        updatedAt: Date.now(),
        mode: current?.mode ?? mode,
      }
      return [updated, ...old.filter((chat) => chat.id !== activeChat)]
    })
  }

  const copyRegex = async (regex: string) => {
    try {
      await navigator.clipboard.writeText(regex)
      add({ role: 'assistant', text: 'Regex copied to the clipboard.' })
    } catch {
      add({ role: 'assistant', text: 'Clipboard access was blocked. Select and copy the regex from the code block.' })
    }
  }

  const send = async (event?: FormEvent, asked?: string) => {
    event?.preventDefault()
    const text = (asked ?? prompt).trim()
    if (!text || busy) return
    setPrompt('')
    add({ role: 'user', text })
    if (mode === 'customers') {
      const history = messages.filter((message) => message.id !== 'welcome' && !message.error)
        .slice(-8).map(({ role, text: said }) => ({ role, text: said }))
      setBusy(true)
      setLive({ text: '', status: '' })
      const stop = new AbortController()
      stopRef.current = stop
      let written = ''
      try {
        // The answer appears as the model writes it; tool look-ups show as a status line meanwhile.
        // The last answer's context lets "which of them…" or "the first one" continue the conversation.
        const last = [...messages].reverse().find((message) => message.role === 'assistant' && message.context)
        const { people, context, suggestions, chart, source, card, open } = await api.assistantStream(text, history, (event) => {
          if (event.type === 'delta') written += event.text ?? ''
          if (event.type === 'reset') written = ''
          setLive({ text: written, status: event.type === 'status' ? event.text ?? '' : '' })
        }, stop.signal, last?.context)
        add({ role: 'assistant', text: written.trim() || 'I could not find an answer.', people, context, suggestions, chart, source, card, open, question: text })
      } catch (error) {
        if (stop.signal.aborted) add({ role: 'assistant', text: written.trim() ? `${written.trim()} … (stopped)` : 'Stopped.' })
        else add({ role: 'assistant', text: (error as Error).message, error: true })
      } finally {
        setLive(null)
        stopRef.current = null
        setBusy(false)
      }
      return
    }
    const reply = localReply(text)
    if (reply) {
      add({ role: 'assistant', text: reply })
      return
    }
    // Earlier turns go along so a follow-up ("make +91 optional") can refine the last regex.
    const history = messages.filter((message) => message.id !== 'welcome' && !message.error)
      .slice(-6).map(({ role, text: said, regex }) => ({ role, text: said, regex }))
    setBusy(true)
    try {
      const result = await api.regexGenerate(text, history)
      add({ role: 'assistant', text: replyFor(result), regex: result.pattern || undefined, matching: result.matching, failing: result.failing })
    } catch (error) {
      add({ role: 'assistant', text: (error as Error).message, error: true })
    } finally {
      setBusy(false)
    }
  }

  // A new chat is only saved once something is asked in it (add() creates it).
  const newChat = () => {
    setActiveChat(`chat-${Date.now()}`)
    setHistoryOpen(false)
  }

  const switchMode = (next: Mode) => {
    if (next === mode || busy) return
    setMode(next)
    newChat()
  }

  // A customer ID in an answer: opens the customer's page once matching has run; before that the page has nothing
  // to show, so it asks Lumi AI for the briefing instead.
  const person = (id: string, how: Message['open'], className = 'genie-id') => how === 'ask'
    ? <button type="button" key={id} className={className} title={`Brief me on ${id}`} disabled={busy} onClick={() => void send(undefined, `Brief me on ${id}`)}>{id}</button>
    : <Link key={id} className={className} to={`/customers/${encodeURIComponent(id)}`} onClick={onClose} title="Open the customer page">{id}</Link>

  return (
    <>
      {open && <button type="button" className="genie-scrim" aria-label="Close Lumi AI panel" onClick={onClose} />}
      <aside id="genie-panel" className={`genie-panel${open ? ' is-open' : ''}`} aria-label="Lumi AI assistant" aria-hidden={!open}>
        <header className="genie-head">
          <div className="genie-title"><BrandSymbol /><div><strong>Lumi AI</strong><span>{mode === 'customers' ? 'Customer assistant' : 'Regex assistant'}</span></div></div>
          <div className="genie-head-actions">
            <button type="button" className="btn btn-ghost btn-icon" onClick={() => newChat()} aria-label="Start a new chat" title="New chat"><Icon name="edit" /></button>
            <button ref={historyButton} type="button" className={`btn btn-ghost btn-icon${historyOpen ? ' is-active' : ''}`} onClick={() => setHistoryOpen((value) => !value)} aria-label="Show chat history" title="Chat history" aria-expanded={historyOpen}><Icon name="history" /></button>
            <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close Lumi AI"><Icon name="x" /></button>
          </div>
        </header>

        <div className="genie-modes" role="tablist" aria-label="What to ask Lumi AI">
          <button type="button" role="tab" aria-selected={mode === 'customers'} className={`genie-mode${mode === 'customers' ? ' is-active' : ''}`} onClick={() => switchMode('customers')} disabled={busy}>Customers</button>
          <button type="button" role="tab" aria-selected={mode === 'regex'} className={`genie-mode${mode === 'regex' ? ' is-active' : ''}`} onClick={() => switchMode('regex')} disabled={busy}>Regex</button>
        </div>

        {historyOpen && <div ref={historyRef} className="genie-history" aria-label="Chat history">
          <div className="genie-history-title">Recent chats</div>
          {!!chatsHere.length && <input type="search" className="genie-history-search" value={historySearch} onChange={(event) => setHistorySearch(event.target.value)} placeholder="Search past questions and answers…" aria-label="Search chat history" autoFocus />}
          {!needle && !!recentQuestions.length && <div className="genie-recent" aria-label="Your last questions">
            <span className="genie-recent-title">Last 3 questions</span>
            {recentQuestions.map((q) => <button type="button" key={`${q.chat}-${q.text}`} className="genie-recent-item" title="Open the answer" onClick={() => openChat(q.chat, q.at)} disabled={busy}>
              <Icon name="history" size={13} /><span>{q.text}</span>
            </button>)}
          </div>}
          {foundChats.map(({ chat, hit, at }) => <button type="button" key={chat.id} className={`genie-history-item${chat.id === activeChat ? ' is-current' : ''}`} onClick={() => openChat(chat.id, at)} disabled={busy}>
            <Icon name="history" size={15} /><span>{chat.title}{hit && hit !== chat.title && <small className="genie-history-hit">{hit.length > 90 ? `${hit.slice(0, 90)}…` : hit}</small>}</span>
          </button>)}
          {!chatsHere.length && <p className="muted text-sm">No saved chats yet.</p>}
          {!!chatsHere.length && !foundChats.length && <p className="muted text-sm">Nothing in your chats matches “{historySearch.trim()}”.</p>}
        </div>}

        <div className="genie-messages" role="log" aria-live="polite" aria-label="Chat history">
          {messages.map((message) => <div key={message.id} id={`genie-msg-${message.id}`} className={`genie-message is-${message.role}${message.error ? ' has-error' : ''}${focus === message.id ? ' is-found' : ''}`}>
            {message.card ? <AnswerCard card={message.card} person={(id) => person(id, message.open)} ask={(q) => void send(undefined, q)} busy={busy} /> : <p>{withIds(message.text, message.people, (id) => person(id, message.open))}</p>}
            {message.chart && <figure className="genie-chart" aria-label={message.chart.title}>
              {message.chart.bars.map((bar) => {
                const top = Math.max(...message.chart!.bars.map((b) => b.value), 1)
                return <div key={bar.label} className="genie-bar">
                  <span className="genie-bar-label" title={bar.label}>{bar.label}</span>
                  <span className="genie-bar-track"><span className="genie-bar-fill" style={{ width: `${(bar.value / top) * 100}%` }} /></span>
                  <span className="genie-bar-value">{bar.value}</span>
                </div>
              })}
            </figure>}
            {!!message.people?.length && <div className="genie-people" aria-label="Customers in this answer">
              {message.people.slice(0, 12).map((id) => person(id, message.open, 'genie-chip'))}
              {message.people.length > 12 && <span className="genie-chip" title="Every customer is listed in the answer">+{message.people.length - 12} more</span>}
            </div>}
            {message.source && <p className="genie-source">{message.source}</p>}
            {message.role === 'assistant' && message.question && !message.error && !message.card?.actions?.length && !!message.suggestions?.length && <div className="genie-after">
              {!!message.suggestions?.length && message.id === messages[messages.length - 1]?.id && !busy && <div className="genie-suggestions" aria-label="Ask next">
                {message.suggestions.map((s) => <button type="button" key={s} className="genie-chip" onClick={() => void send(undefined, s)}>{s}</button>)}
              </div>}
            </div>}
            {message.regex && <div className="genie-code-wrap"><code>{message.regex}</code><button type="button" className="btn btn-sm" onClick={() => void copyRegex(message.regex!)}><Icon name="copy" size={15} /> Copy</button>
              {(!!message.matching?.length || !!message.failing?.length) && <ul className="genie-examples" aria-label="Examples">
                {message.matching?.map((value) => <li key={`ok-${value}`}><span className="is-pass">✓</span><code>{value}</code></li>)}
                {message.failing?.map((item) => <li key={`bad-${item.value}`}><span className="is-fail">✗</span><code>{item.value || '(empty)'}</code>{item.why && <span className="why">{item.why}</span>}</li>)}
              </ul>}
            </div>}
          </div>)}
          {busy && live?.text && <div className="genie-message is-assistant"><p>{live.text}<span className="genie-caret" aria-hidden="true" /></p></div>}
          {busy && !live?.text && <div className="genie-message is-assistant"><p className="genie-thinking"><span /> {live ? `${live.status || 'Thinking'}…` : 'Writing a regex…'}</p></div>}
          <div ref={bottom} />
        </div>

        <div className="genie-compose-wrap">
          {mode === 'customers' ? <div className="genie-prompts">
            <button type="button" className="genie-chip" onClick={() => setPrompt('Brief me on ')}>Brief me on…</button>
            <button type="button" className="genie-chip" onClick={() => setPrompt('Find customer ')}>Find a customer</button>
            <button type="button" className="genie-chip" onClick={() => setPrompt('Why is the trust score low for ')}>Trust score</button>
            <button type="button" className="genie-chip" onClick={() => setPrompt('Is KYC up to date for ')}>KYC status</button>
          </div> : <div className="genie-prompts">
            <button type="button" className="genie-chip" onClick={() => setPrompt('What can you do?')}>What can you do?</button>
            <button type="button" className="genie-chip" onClick={() => setPrompt('Indian mobile number with optional +91')}>Mobile with +91</button>
            <button type="button" className="genie-chip" onClick={() => setPrompt('Office or home address line')}>Address line</button>
            <button type="button" className="genie-chip" onClick={() => setPrompt('PAN number')}>PAN</button>
            <button type="button" className="genie-chip" onClick={() => setPrompt('Email address up to 50 characters')}>Email</button>
          </div>}
          <form className="genie-compose" onSubmit={send}>
            <textarea value={prompt} onChange={(event) => {
              // Starting a new question re-warms the model if the panel has been open a while (the server skips
              // it when it was done in the last few minutes).
              if (!prompt && event.target.value && mode === 'customers') api.assistantWarm().catch(() => { /* only a speed-up */ })
              setPrompt(event.target.value)
            }} onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit() }
            }} placeholder={mode === 'customers' ? 'Ask about a customer, e.g. Brief me on Rohan Kumar…' : 'Describe any format, e.g. Indian mobile with +91…'} aria-label="Ask Lumi AI" rows={2} disabled={busy} />
            {busy && live
              ? <button type="button" className="btn btn-icon" aria-label="Stop the answer" title="Stop" onClick={() => stopRef.current?.abort()}><Icon name="x" /></button>
              : <button type="submit" className="btn btn-primary btn-icon" aria-label="Send message" disabled={!prompt.trim() || busy}><Icon name="chevronRight" /></button>}
          </form>
          {mode === 'customers' && modelUp !== null && <p className={`genie-status${modelUp ? ' is-up' : ' is-down'}`} role="status">
            <span aria-hidden="true" />{modelUp ? 'AI model online: any question works.' : 'AI model offline: quick questions (counts, details, follow-ups) still work.'}
          </p>}
          <p className="genie-footnote">{mode === 'customers'
            ? 'Answers use only Lumina data you are allowed to see. The AI runs on our own servers; it can read, not change.'
            : 'Regexes are checked before they are shown. Test one in Data quality before applying it.'}</p>
        </div>
      </aside>
    </>
  )
}

function BrandSymbol() {
  return <span className="genie-symbol" aria-hidden="true"><BrandMark size={22} /></span>
}


// The answer text with each customer ID it names turned into a clickable ID.
function withIds(text: string, people: string[] | undefined, render: (id: string) => ReactNode) {
  const ids = (people ?? []).filter((id) => id.length >= 4)
  if (!ids.length) return text
  const pattern = new RegExp(`(${ids.map((id) => id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'g')
  return text.split(pattern).map((part, i) => (i % 2 ? <span key={i}>{render(part)}</span> : part))
}

// A customer briefing or a data summary: big numbers, one block per record or list, things to check, next questions.
function AnswerCard({ card, person, ask, busy }: { card: AssistantCard; person: (id: string) => ReactNode; ask: (question: string) => void; busy: boolean }) {
  return <div className={`genie-card is-${card.kind}`}>
    <div className="genie-card-head"><strong>{card.title}</strong>{card.subtitle && <span>{card.subtitle}</span>}</div>
    {!!card.stats?.length && <dl className="genie-card-stats">
      {card.stats.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>}
    {card.sections?.map((section) => <section key={section.title + (section.id ?? '')} className="genie-card-section">
      <h4>{section.title}{section.id && <> · {person(section.id)}</>}</h4>
      <dl>{section.rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    </section>)}
    {card.columns && card.table && <table className="genie-compare">
      <thead><tr><th>Detail</th>{card.columns.map((c) => <th key={c.id}>{person(c.id)}{c.source && <small>{c.source}</small>}</th>)}</tr></thead>
      <tbody>{card.table.map(([label, first, second, state]) => <tr key={label} className={`is-${state}`} title={state === 'same' ? 'Same in both' : state === 'only' ? 'Sent by only one record' : 'Different'}>
        <th scope="row">{label}</th><td>{first}</td><td>{second}</td>
      </tr>)}</tbody>
    </table>}
    {!!card.flags?.length && <ul className="genie-card-flags" aria-label="Things to check">
      {card.flags.map((flag) => <li key={flag.text} className={`is-${flag.tone}`}>{flag.tone === 'warn' ? '⚠' : 'ℹ'} {flag.text}</li>)}
    </ul>}
    {!!card.actions?.length && <div className="genie-card-actions">
      {card.actions.map((action) => <button type="button" key={action.label} className="btn btn-sm" disabled={busy} onClick={() => ask(action.ask)}>{action.label}</button>)}
    </div>}
  </div>
}
