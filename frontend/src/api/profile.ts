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

export const getProfile = () => api<Profile>('/me/profile')

export const saveProfile = (profile: Profile) =>
  api<Profile>('/me/profile', { method: 'PUT', body: JSON.stringify(profile) })
