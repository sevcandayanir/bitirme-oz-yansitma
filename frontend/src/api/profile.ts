import { api } from './client'

export type Profile = {
  age_range: string | null
  marital_status: string | null
  education_occupation: string | null
  life_conditions: string | null
  important_events: string | null
  stated_concerns: string | null
  goals: string | null
  preferred_style: 'dinleme' | 'soru' | 'karisik' | null
  has_trusted_person: 'evet' | 'hayir' | 'emin_degilim' | null
}

export const EMPTY_PROFILE: Profile = {
  age_range: null,
  marital_status: null,
  education_occupation: null,
  life_conditions: null,
  important_events: null,
  stated_concerns: null,
  goals: null,
  preferred_style: null,
  has_trusted_person: null,
}

export const AGE_RANGES = ['18-24', '25-34', '35-44', '45-54', '55-64', '65+']

// Sohbetler arası onaylı kısa özet (varsayılan kapalı).
export type Memory = { memory_opt_in: boolean; memory_summary: string | null }

export const getMemory = () => api<Memory>('/me/memory')

export const saveMemory = (memory: Memory) =>
  api<Memory>('/me/memory', { method: 'PUT', body: JSON.stringify(memory) })

export const getProfile = () => api<Profile>('/me/profile')

export const saveProfile = (profile: Profile) =>
  api<Profile>('/me/profile', { method: 'PUT', body: JSON.stringify(profile) })

// Hesabı; profil, sohbet, mesaj ve not dahil tüm verileriyle kalıcı olarak siler.
export const deleteAccount = () => api<void>('/me', { method: 'DELETE' })
