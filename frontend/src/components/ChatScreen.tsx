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
import { Icon } from './Icon'
import { Brand, LogoMark } from './Logo'
import { Scene } from './Scene'
import { TracePanel } from './TracePanel'
import { UsageNotice } from './UsageNotice'

const STARTERS = [
  'Bugün aklımı kurcalayan bir şey var.',
  'Son zamanlarda kendimi biraz yorgun hissediyorum.',
  'Bir kararın eşiğindeyim, düşünmek istiyorum.',
]

type Pending = { conversationId: string; content: string }

type Props = {
  freshLogin: boolean // giriş yeni yapıldı: karşılamalı yeni bir sohbet açılır
  onStarted: () => void
  onLogout: () => void
  onOpenProfile: () => void
}

export function ChatScreen({ freshLogin, onStarted, onLogout, onOpenProfile }: Props) {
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
  const [toDelete, setToDelete] = useState<Conversation | null>(null) // silme onayı beklenen sohbet
  const endRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const deleteDialog = useRef<HTMLDialogElement>(null)
  // İstek sürerken ekran değişebilir; state o anki değeri vermez, bu yüzden ref kullanılır.
  const activeId = useRef<string | null>(null) // ekrandaki sohbet
  const switches = useRef(0) // son sohbet değiştirme isteği; geç gelen eski istek yok sayılır
  const sendingRef = useRef(false) // Enter'a art arda basınca ikinci istek gitmesin
  const replies = useRef(0) // sohbet yüklenirken yanıt geldiyse liste yeniden alınır
  const login = useRef<Promise<Conversation> | null>(null) // giriş sohbeti bir kez açılır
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

  // Sayfa yenilenince son konuşmayı yükler; girişten sonra ya da hiç yoksa yenisini başlatır.
  useEffect(() => {
    const request = ++switches.current
    ;(async () => {
      let existing = await listConversations()
      if (freshLogin || !existing.length) {
        login.current ??= createConversation(true)
        const started = await login.current
        onStarted()
        existing = [started, ...existing.filter((c) => c.id !== started.id)]
      }
      const conversation = existing[0]
      setConversations(existing)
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

  // Henüz bir şey yazılmadıysa karşılama, başlangıç ekranının başlığında gösterilir.
  const notStarted = messages.every((m) => m.kind === 'greeting') && !pendingHere
  const greeting = messages.find((m) => m.kind === 'greeting')?.content

  const inSafetyFlow = messages.findLast((m) => m.role === 'assistant')?.kind === 'safety'
  const placeholder =
    usage?.state === 'doldu' && !inSafetyFlow ? 'Bugünlük sohbet hakkın doldu.' : 'Mesajını yaz…'

  // Yazı alanı içindeki metinle (ya da ipucuyla) birlikte büyür; üst sınırı CSS'teki max-height koyar.
  useEffect(() => {
    const input = inputRef.current
    if (!input) return
    input.style.height = 'auto'
    input.style.height = `${input.scrollHeight}px`
  }, [draft, placeholder])

  // Dar ekranda sohbet listesi üstte açılır; Escape ile kapanır.
  useEffect(() => {
    if (!showList) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowList(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [showList])

  function askDelete(conversation: Conversation) {
    setToDelete(conversation)
    deleteDialog.current?.showModal()
  }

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
      const [all, loaded] = await Promise.all([listConversations(), listMessages(conversation.id)])
      setConversations(all)
      if (request !== switches.current) return
      show(conversation.id, loaded)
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

  const label = (c: Conversation) =>
    c.title ??
    new Date(c.created_at).toLocaleString('tr-TR', {
      day: 'numeric',
      month: 'long',
      hour: '2-digit',
      minute: '2-digit',
    })

  return (
    <div className="app">
      <aside className={`sidebar ${showList ? 'open' : ''}`} id="sohbetler">
        <div className="sidebar-top">
          <Brand size={36} />
          <button
            type="button"
            className="icon-button narrow-only"
            onClick={() => setShowList(false)}
            aria-label="Listeyi kapat"
          >
            <Icon name="close" />
          </button>
        </div>
        <button type="button" className="new-chat" onClick={startNew}>
          <Icon name="plus" />
          Yeni konuşma
        </button>
        <h2>Sohbetlerim</h2>
        <ul className="conversation-list" aria-label="Sohbetlerim">
          {conversations.map((c) => (
            <li key={c.id} className={c.id === conversationId ? 'active' : undefined}>
              <button
                type="button"
                className="open-chat"
                onClick={() => open(c.id)}
                aria-current={c.id === conversationId ? 'true' : undefined}
              >
                {label(c)}
              </button>
              <button
                type="button"
                className="icon-button"
                onClick={() => askDelete(c)}
                aria-label={`${label(c)} sohbetini sil`}
              >
                <Icon name="trash" />
              </button>
            </li>
          ))}
        </ul>
        <nav className="sidebar-foot">
          <button type="button" className="ghost" onClick={onOpenProfile}>
            <Icon name="user" />
            Profilim
          </button>
          <button type="button" className="ghost" onClick={onLogout}>
            <Icon name="exit" />
            Çıkış
          </button>
        </nav>
      </aside>
      {showList && <div className="backdrop" onClick={() => setShowList(false)} />}

      <main className="chat">
        <header className="chat-header narrow-only">
          <button
            type="button"
            className="icon-button"
            onClick={() => setShowList(true)}
            aria-expanded={showList}
            aria-controls="sohbetler"
            aria-label="Sohbetlerim ve profil"
          >
            <Icon name="menu" />
          </button>
          <Brand size={32} />
          <button
            type="button"
            className="icon-button"
            onClick={startNew}
            aria-label="Yeni konuşma"
          >
            <Icon name="plus" />
          </button>
        </header>

        <p className="note">
          Bu sistem bir psikolog veya terapist değildir; tanı ve tedavi sunmaz. Acil bir durumda
          112’yi arayın.
        </p>

        <section className="messages" aria-live="polite">
          {conversationId && notStarted && (
            <div className="empty">
              <Scene shift={210}>
                <p className={greeting ? 'greeting recall' : 'greeting'}>{greeting ?? 'Merhaba, bugün nasılsın?'}</p>
                {!greeting && <p>Aklından geçenleri yazarak başlayabilirsin.</p>}
              </Scene>
              <div className="starters">
                {STARTERS.map((s) => (
                  <button key={s} type="button" className="chip" onClick={() => {
                      setDraft(s)
                      inputRef.current?.focus()
                    }}>
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {(notStarted ? [] : messages).map((m) => (
            <div key={m.id} className={`row ${m.role}`}>
              {m.role === 'assistant' && <LogoMark size={28} />}
              <div className={`bubble ${m.role} ${m.kind}`}>
                {m.content}
                {demoMode && conversationId && m.role === 'assistant' && m.kind !== 'greeting' && (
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
            ref={inputRef}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) submit(e)
            }}
            placeholder={placeholder}
            maxLength={4000}
            rows={1}
            aria-label="Mesaj"
          />
          <button type="submit" className="primary send" disabled={sending || !draft.trim()}>
            Gönder
          </button>
        </form>
        <p className="keys">Enter gönderir, Shift+Enter alt satır</p>
      </main>

      <dialog ref={deleteDialog} className="confirm" aria-labelledby="sil-baslik">
        <h2 id="sil-baslik">Bu sohbet ve tüm mesajları kalıcı olarak silinsin mi?</h2>
        {toDelete && <p>{label(toDelete)}</p>}
        <div className="actions">
          <button type="button" className="secondary" onClick={() => deleteDialog.current?.close()}>
            Vazgeç
          </button>
          <button
            type="button"
            className="danger"
            onClick={() => {
              deleteDialog.current?.close()
              if (toDelete) remove(toDelete.id)
            }}
          >
            Sohbeti sil
          </button>
        </div>
      </dialog>
    </div>
  )
}
