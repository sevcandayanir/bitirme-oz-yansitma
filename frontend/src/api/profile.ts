import { api } from './client'

// Kısa tanışma testi. Metinlerin danışman için listesi: docs/tanisma_testi.md
export const TEST_QUESTIONS = [
  {
    key: 'test_hard_day',
    text: 'Zor bir günün sonunda ilk ne yapmak istersin?',
    options: [
      ['yalniz', 'Biraz yalnız kalmak'],
      ['konusmak', 'Biriyle konuşmak'],
      ['oyalanmak', 'Kafamı dağıtacak bir şey yapmak'],
      ['hareket', 'Dışarı çıkmak, hareket etmek'],
    ],
  },
  {
    key: 'test_stuck',
    text: 'Aklına bir şey takıldığında genelde ne yaparsın?',
    options: [
      ['dusunmek', 'Uzun uzun düşünürüm'],
      ['cozmek', 'Hemen çözmeye çalışırım'],
      ['ara_vermek', 'Bir süre kenara koyarım'],
      ['danismak', 'Birine danışırım'],
    ],
  },
  {
    key: 'test_deciding',
    text: 'Karar verirken en çok neye güvenirsin?',
    options: [
      ['mantik', 'Artıları ve eksileri tartmaya'],
      ['ic_ses', 'İçimden gelen sese'],
      ['yakinlar', 'Yakınlarımın fikrine'],
      ['zaman', 'Zamana bırakmaya'],
    ],
  },
  {
    key: 'test_sharing',
    text: 'Duygularını anlatmak sana nasıl gelir?',
    options: [
      ['kolay', 'Kolay gelir'],
      ['konuya_gore', 'Konuya göre değişir'],
      ['zor', 'Zor gelir'],
      ['yazarak', 'Yazınca daha kolay gelir'],
    ],
  },
  {
    key: 'test_explaining',
    text: 'Sana bir şey anlatılırken hangisini seversin?',
    options: [
      ['kisa', 'Kısa ve net olmasını'],
      ['ornekli', 'Örneklerle anlatılmasını'],
      ['ayrintili', 'Ayrıntılı olmasını'],
    ],
  },
] as const

export type TestAnswers = Record<(typeof TEST_QUESTIONS)[number]['key'], string | null>

export const EMPTY_TEST: TestAnswers = {
  test_hard_day: null,
  test_stuck: null,
  test_deciding: null,
  test_sharing: null,
  test_explaining: null,
}

export const hasAnswers = (answers: TestAnswers) => TEST_QUESTIONS.some((q) => answers[q.key])

export type Profile = TestAnswers & {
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
  ...EMPTY_TEST,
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
