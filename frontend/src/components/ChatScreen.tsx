import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError } from '../api/client'
import {
  createConversation,
  deleteConversation,
  getDemoMode,
  getUsage,
  listConversations,
  listMessages,
  sendMessage,
  type Conversation,
  type Message,
  type Usage,
} from '../api/chat'
import { Brand, LogoMark } from './Logo'
import { TracePanel } from './TracePanel'
import { UsageNotice } from './UsageNotice'

const STARTERS = [
  'Bugün aklımı kurcalayan bir şey var.',
  'Son zamanlarda kendimi biraz yorgun hissediyorum.',
  'Bir kararın eşiğindeyim, düşünmek istiyorum.',
]

type Pending = { conversationId: string; content: string }

type Props = { onLogout: () => void; onOpenProfile: () => void }

export function ChatScreen({ onLogout, onOpenProfile }: Props) {
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [draft, setDraft] = useState('')
  // Yanıtı beklenen mesaj ait olduğu sohbetle birlikte tutulur; yalnızca o sohbette gösterilir.
  const [pending, setPending] = useState<Pending | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [demoMode, setDemoMode] = useState(false)
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [showList, setShowList] = useState(false)
  const [usage, setUsage] = useState<Usage | null>(null)
  const endRef = useRef<HTMLDivElement>(null)
  // İstek sürerken ekran değişebilir; state o anki değeri vermez, bu yüzden ref kullanılır.
  const activeId = useRef<string | null>(null) // ekrandaki sohbet
  const switches = useRef(0) // son sohbet değiştirme isteği; geç gelen eski istek yok sayılır
  const sendingRef = useRef(false) // Enter'a art arda basınca ikinci istek gitmesin
  const replies = useRef(0) // sohbet yüklenirken yanıt geldiyse liste yeniden alınır
  const unsent = useRef(new Map<string, string>()) // başka sohbetteyken gönderilemeyen mesajlar

  const sending = pending !== null
  const pendingHere = pending?.conversationId === conversationId ? pending : null

  const show = (id: string, loaded: Message[]) => {
    activeId.current = id
    setConversationId(id)
    setMessages(loaded)
    const lost = unsent.current.get(id)
    if (lost) {
      unsent.current.delete(id)
      restoreDraft(lost)
    }
  }

  // Gönderilemeyen metin, bu arada yazılanı silmeden kutuya geri konur.
  const restoreDraft = (content: string) =>
    setDraft((prev) => (prev.trim() ? `${content}\n${prev}` : content))

  const handleError = (err: unknown) => {
    if (err instanceof ApiError && err.status === 401) return onLogout()
    setError(err instanceof Error ? err.message : 'Bir hata oluştu.')
  }

  // Açılışta son konuşmayı yükler; hiç yoksa yeni bir konuşma başlatır.
  useEffect(() => {
    const request = ++switches.current
    ;(async () => {
      const existing = await listConversations()
      const conversation = existing[0] ?? (await createConversation())
      setConversations(existing.length ? existing : [conversation])
      const loaded = await listMessages(conversation.id)
      if (request === switches.current) show(conversation.id, loaded)
      setDemoMode(await getDemoMode())
    })().catch(handleError)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Kalan süre her mesajdan sonra ve yarım dakikada bir sunucudan alınır. Alınamazsa sohbet
  // engellenmez; sınırı zaten sunucu uygular.
  useEffect(() => {
    const refresh = () => getUsage().then(setUsage, () => undefined)
    refresh()
    const timer = window.setInterval(refresh, 30_000)
    return () => window.clearInterval(timer)
  }, [])

  // Süslü parantez bilinçli: yeni Chromium sürümlerinde scrollIntoView bir Promise döndürüyor ve
  // useEffect dönen değeri temizlik fonksiyonu sanıp hata veriyordu (ekran boş kalıyordu).
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, pendingHere])

  async function submit(event: FormEvent) {
    event.preventDefault()
    const content = draft.trim()
    if (!content || !conversationId || sendingRef.current) return
    const target = conversationId
    sendingRef.current = true
    // Kullanıcının mesajı yanıt beklenmeden ekranda gösterilir.
    setPending({ conversationId: target, content })
    setDraft('')
    setError(null)
    try {
      const { user_message, assistant_message, usage: latest } = await sendMessage(target, content)
      replies.current++
      // Bu arada başka sohbete geçildiyse yanıt ekrana eklenmez; o sohbet açılınca yüklenir.
      if (activeId.current === target) {
        setMessages((prev) => [...prev, user_message, assistant_message])
      }
      setUsage(latest)
    } catch (err) {
      if (activeId.current === target) restoreDraft(content)
      else unsent.current.set(target, content)
      handleError(err)
    } finally {
      sendingRef.current = false
      setPending(null)
    }
  }

  async function startNew() {
    const request = ++switches.current
    try {
      const conversation = await createConversation()
      setConversations(await listConversations())
      if (request !== switches.current) return
      show(conversation.id, [])
      setShowList(false)
    } catch (err) {
      handleError(err)
    }
  }

  async function open(id: string) {
    const request = ++switches.current
    try {
      let seen: number
      let loaded: Message[]
      do {
        seen = replies.current
        loaded = await listMessages(id)
      } while (seen !== replies.current)
      if (request !== switches.current) return
      show(id, loaded)
      setShowList(false)
    } catch (err) {
      handleError(err)
    }
  }

  async function remove(id: string) {
    if (!window.confirm('Bu sohbet ve tüm mesajları kalıcı olarak silinsin mi?')) return
    try {
      await deleteConversation(id)
      const rest = await listConversations()
      setConversations(rest)
      if (id === activeId.current) {
        if (rest[0]) await open(rest[0].id)
        else await startNew()
      }
    } catch (err) {
      handleError(err)
    }
  }

  const inSafetyFlow = messages.findLast((m) => m.role === 'assistant')?.kind === 'safety'

  const label = (c: Conversation) =>
    c.title ??
    new Date(c.created_at).toLocaleString('tr-TR', {
      day: 'numeric',
      month: 'long',
      hour: '2-digit',
      minute: '2-digit',
    })

  return (
    <main className="chat">
      <header className="chat-header">
        <Brand size={34} />
        <nav>
          <button className="ghost" onClick={startNew}>
            + Yeni konuşma
          </button>
          <button className="ghost" onClick={() => setShowList((v) => !v)} aria-expanded={showList}>
            Sohbetlerim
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

      {showList && (
        <ul className="conversation-list" aria-label="Sohbetlerim">
          {conversations.map((c) => (
            <li key={c.id} className={c.id === conversationId ? 'active' : undefined}>
              <button type="button" className="ghost" onClick={() => open(c.id)}>
                {label(c)}
              </button>
              <button
                type="button"
                className="ghost danger"
                onClick={() => remove(c.id)}
                aria-label={`${label(c)} sohbetini sil`}
              >
                Sil
              </button>
            </li>
          ))}
        </ul>
      )}

      <section className="messages" aria-live="polite">
        {messages.length === 0 && !pendingHere && (
          <div className="empty">
            <LogoMark size={56} />
            <p className="greeting">Merhaba, bugün nasılsın?</p>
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
        {pendingHere && (
          <div className="row user">
            <div className="bubble user normal">{pendingHere.content}</div>
          </div>
        )}
        {pendingHere && (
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

      {usage && <UsageNotice usage={usage} inSafetyFlow={inSafetyFlow} />}

      <form className="composer" onSubmit={submit}>
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) submit(e)
          }}
          placeholder={
            usage?.state === 'doldu' && !inSafetyFlow
              ? 'Bugünlük sohbet hakkın doldu.'
              : 'Mesajını yaz… (Enter gönderir, Shift+Enter alt satır)'
          }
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
