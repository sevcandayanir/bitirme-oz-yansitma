import { api } from './client'

export type Conversation = { id: string; title: string | null; created_at: string }

export type Message = {
  id: string
  role: 'user' | 'assistant'
  content: string
  kind: 'normal' | 'safety' | 'fallback' | 'limit'
  created_at: string
}

// Günlük sohbet hakkı. Süre sunucuda ölçülür; arayüz yalnızca gösterir.
export type Usage = {
  state: 'kapali' | 'acik' | 'mola' | 'son_bolum' | 'doldu'
  limit_minutes: number
  break_minutes: number
  remaining_minutes: number
  remaining_messages: number
  renews_at: string | null
}

export const getUsage = () => api<Usage>('/me/usage')

export const listConversations = () => api<Conversation[]>('/conversations')

export const createConversation = () =>
  api<Conversation>('/conversations', { method: 'POST', body: JSON.stringify({}) })

export const deleteConversation = (conversationId: string) =>
  api<void>(`/conversations/${conversationId}`, { method: 'DELETE' })

export const listMessages = (conversationId: string) =>
  api<Message[]>(`/conversations/${conversationId}/messages`)

export const sendMessage = (conversationId: string, content: string) =>
  api<{ user_message: Message; assistant_message: Message; usage: Usage }>(
    `/conversations/${conversationId}/messages`,
    { method: 'POST', body: JSON.stringify({ content }) },
  )

// Süreç paneli (yalnızca backend'de DEMO_MODE açıkken)
export type Trace = {
  pipeline_version?: string
  risk?: {
    level: string
    source: string
    signals: string[]
    lexicon_level: string
    llm_level: string | null
    llm_called: boolean
    llm_error: boolean
    rationale?: string | null
    markers?: string[]
    floor_reason?: string | null
    intent_check?: boolean
    assessment?: {
      kaynak?: string
      zaman?: string
      mevcut_dusunce?: string
      niyet?: string
      plan?: string
      arac_erisimi?: string
      yakin_tehlike?: string
      gecmis_risk?: boolean
      mevcut_durum_sorulmali?: boolean
    }
  }
  analysis?: {
    available?: false
    konu?: string
    duygular?: string[]
    otomatik_dusunce?: string | null
    carpitma?: string
    konusma_amaci?: string
    etik_kategori?: string
    yogunluk?: string
    kararsizlik?: boolean
    celiskili_duygu?: boolean
    olasi_mekanizmalar?: string[]
    olasi_duygular?: string[]
    davranis_beyani?: boolean
    sorulan_hipotez_cevabi?: string
    dinleme_tercihi?: string
    kisilerarasi_etki?: string
    guven?: number
    // Formülasyon (F1); metin alanları yalnızca demo modunda gelir.
    durum?: string | null
    davranis?: string | null
    davranis_turu?: string
    pratik_sorun?: boolean
    hedef_ifadesi?: string | null
  }
  safety?: {
    before: string
    after: string
    reason: string
    step: number
    quiet: number
    past_risk: boolean
    both?: string | null
    answered_question?: boolean
    safety_text?: string
    question?: string | null
  }
  strategy?: {
    strategy: string
    rule_id: string
    rationale: string
    rag_filters: string[]
    evidence?: string[]
    previous_strategy?: string | null
    fit?: string
    template?: string
  }
  listening_mode?: { active: boolean; changed: boolean }
  emotion_guard?: { moved_to_guess: string[]; dropped_negated: string[] }
  target_guard?: { konu: string; etki_once: string; etki_sonra: string }
  hypotheses?: {
    new?: string[]
    confirmed?: string[]
    rejected?: string[]
    previously_rejected?: string[]
    uncertain?: string[]
    ignored?: string[]
    answered?: string | null
    active: { mechanism: string; status: string; origin: string; basis?: string | null }[]
  }
  // BDT esinli adım (PR A) ve vaka formülasyonu (F1, gözlem modu: yanıtı değiştirmez)
  bdt?: { before: string; after: string; reason: string; used: boolean; turns: number }
  formulation?: FormulationTrace
  validation?: {
    checked: boolean
    reason?: string
    attempts?: number
    result?: string
    findings?: { attempt: number; code: string }[]
  }
  rag?: {
    used: boolean
    reason?: string | null
    error?: string
    min_score?: number
    documents?: { id: string; title: string; heading: string; score: number }[]
  }
  llm?: {
    called: boolean
    reason?: string
    safety_text?: string
    model?: string
    latency_ms?: number
    history_messages?: number
    supportive_mode?: boolean
    support_reminder?: boolean
    profile_context?: boolean
    ethics_policy?: string | null
    safety_check?: boolean
    verification_question?: boolean
    verification_target?: string | null
    verification_asked?: boolean
    interpersonal_instruction?: boolean
    hypothesis_instruction?: boolean
    no_question_turn?: boolean
    error?: string
  }
}

export type FormulationCycle = {
  status: string
  said: string[]
  missing: string[]
  duygular: string[]
  davranis_turu?: string | null
  fields?: { durum?: string; dusunce?: string; davranis?: string }
}

export type FormulationTrace = {
  mode: string
  updated: boolean
  reason?: string | null
  error?: string
  changes?: { kind: string; action: string; reason: string; field?: string; fields?: string[] }[]
  state?: {
    problems: {
      status: string
      konu: string | null
      pratik_sorun: boolean
      active: boolean
      text?: string | null
      cycles: FormulationCycle[]
      goals: { status: string; text?: string | null }[]
    }[]
    plan: { technique: string | null; step: string | null }
  }
}

export const getDemoMode = () =>
  api<{ demo_mode: boolean }>('/conversations/demo-mode').then((r) => r.demo_mode)

export const getTrace = (conversationId: string, messageId: string) =>
  api<Trace>(`/conversations/${conversationId}/messages/${messageId}/trace`)
