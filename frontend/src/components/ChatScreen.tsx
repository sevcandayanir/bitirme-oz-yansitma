import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError } from '../api/client'
import {
  createConversation,
  getDemoMode,
  listConversations,
  listMessages,
  sendMessage,
  type Message,
} from '../api/chat'
import { Brand, LogoMark } from './Logo'
import { TracePanel } from './TracePanel'

const STARTERS = [
  'Bugün aklımı kurcalayan bir şey var.',
  'Son zamanlarda kendimi biraz yorgun hissediyorum.',
  'Bir kararın eşiğindeyim, düşünmek istiyorum.',
]

type Props = { onLogout: () => void; onOpenProfile: () => void }

export function ChatScreen({ onLogout, onOpenProfile }: Props) {
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [demoMode, setDemoMode] = useState(false)
  const endRef = useRef<HTMLDivElement>(null)

  const handleError = (err: unknown) => {
    if (err instanceof ApiError && err.status === 401) return onLogout()
    setError(err instanceof Error ? err.message : 'Bir hata oluştu.')
  }

  // Açılışta son konuşmayı yükler; hiç yoksa yeni bir konuşma başlatır.
  useEffect(() => {
    ;(async () => {
      const conversations = await listConversations()
      const conversation = conversations[0] ?? (await createConversation())
      setConversationId(conversation.id)
      setMessages(await listMessages(conversation.id))
      setDemoMode(await getDemoMode())
    })().catch(handleError)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Süslü parantez bilinçli: yeni Chromium sürümlerinde scrollIntoView bir Promise döndürüyor ve
  // useEffect dönen değeri temizlik fonksiyonu sanıp hata veriyordu (ekran boş kalıyordu).
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  async function submit(event: FormEvent) {
    event.preventDefault()
    const content = draft.trim()
    if (!content || !conversationId) return
    // Kullanıcının mesajı yanıt beklenmeden ekranda gösterilir.
    const pending: Message = {
      id: `bekleyen-${Date.now()}`,
      role: 'user',
      content,
      kind: 'normal',
      created_at: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, pending])
    setDraft('')
    setSending(true)
    setError(null)
    try {
      const { user_message, assistant_message } = await sendMessage(conversationId, content)
      setMessages((prev) => [...prev.filter((m) => m.id !== pending.id), user_message, assistant_message])
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== pending.id))
      setDraft(content)
      handleError(err)
    } finally {
      setSending(false)
    }
  }

  async function startNew() {
    try {
      const conversation = await createConversation()
      setConversationId(conversation.id)
      setMessages([])
    } catch (err) {
      handleError(err)
    }
  }

  return (
    <main className="chat">
      <header className="chat-header">
        <Brand size={34} />
        <nav>
          <button className="ghost" onClick={startNew}>
            + Yeni konuşma
          </button>
          <button className="ghost" onClick={onOpenProfile}>
            Profilim
          </button>
          <button className="ghost" onClick={onLogout}>
            Çıkış
          </button>
        </nav>
      </header>

      <p className="note">
        Bu sistem bir psikolog veya terapist değildir; tanı ve tedavi sunmaz. Acil bir durumda
        112’yi arayın.
      </p>

      <section className="messages" aria-live="polite">
        {messages.length === 0 && (
          <div className="empty">
            <LogoMark size={56} />
            <p>Aklından geçenleri yazarak başlayabilirsin.</p>
            <div className="starters">
              {STARTERS.map((s) => (
                <button key={s} type="button" className="chip" onClick={() => setDraft(s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={`row ${m.role}`}>
            {m.role === 'assistant' && <LogoMark size={28} />}
            <div className={`bubble ${m.role} ${m.kind}`}>
              {m.content}
              {demoMode && conversationId && m.role === 'assistant' && (
                <TracePanel conversationId={conversationId} messageId={m.id} />
              )}
            </div>
          </div>
        ))}
        {sending && (
          <div className="row assistant">
            <LogoMark size={28} />
            <div className="bubble assistant typing" aria-label="Yazıyor…">
              <span />
              <span />
              <span />
            </div>
          </div>
        )}
        <div ref={endRef} />
      </section>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      <form className="composer" onSubmit={submit}>
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) submit(e)
          }}
          placeholder="Mesajını yaz… (Enter gönderir, Shift+Enter alt satır)"
          maxLength={4000}
          rows={2}
          aria-label="Mesaj"
        />
        <button type="submit" className="primary send" disabled={sending || !draft.trim()}>
          Gönder
        </button>
      </form>
    </main>
  )
}
