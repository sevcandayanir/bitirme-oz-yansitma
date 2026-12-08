import { api } from './client'

export type Conversation = { id: string; title: string | null; created_at: string }

export type Message = {
  id: string
  role: 'user' | 'assistant'
  content: string
  kind: 'normal' | 'safety' | 'fallback'
  created_at: string
}

export const listConversations = () => api<Conversation[]>('/conversations')

export const createConversation = () =>
  api<Conversation>('/conversations', { method: 'POST', body: JSON.stringify({}) })

export const listMessages = (conversationId: string) =>
  api<Message[]>(`/conversations/${conversationId}/messages`)

export const sendMessage = (conversationId: string, content: string) =>
  api<{ user_message: Message; assistant_message: Message }>(
    `/conversations/${conversationId}/messages`,
    { method: 'POST', body: JSON.stringify({ content }) },
  )
