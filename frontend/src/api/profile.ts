import { api } from './client'

export type Profile = {
  stated_concerns: string | null
  goals: string | null
  important_events: string | null
  life_conditions: string | null
  age_range: string | null
  marital_status: string | null
  education_occupation: string | null
  test_hard_day: string | null
  test_stuck: string | null
  test_deciding: string | null
  test_sharing: string | null
  test_explaining: string | null
  preferred_style: string | null
  has_trusted_person: string | null
}

export const EMPTY_PROFILE: Profile = {
  stated_concerns: null,
  goals: null,
  important_events: null,
  life_conditions: null,
  age_range: null,
  marital_status: null,
  education_occupation: null,
  test_hard_day: null,
  test_stuck: null,
  test_deciding: null,
  test_sharing: null,
  test_explaining: null,
  preferred_style: null,
  has_trusted_person: null,
}

const AGE_RANGES = ['18-24', '25-34', '35-44', '45-54', '55-64', '65+']

export type Question = { key: keyof Profile; text: string } & (
  | { kind: 'text'; hint: string; max: number; long?: boolean }
  | { kind: 'choice'; options: [value: string, label: string][] }
)

// Tanışma adımları ve Profilim'deki bölümler. Danışman için liste: docs/tanisma_testi.md
export const STEPS: { key: string; title: string; questions: Question[] }[] = [
  {
    key: 'gelis',
    title: 'Buraya gelişin',
    questions: [
      {
        key: 'stated_concerns',
        text: 'Seni buraya ne getirdi?',
        kind: 'text',
        hint: 'Birkaç kelime yeterli.',
        max: 2000,
        long: true,
      },
      {
        key: 'goals',
        text: 'Buradan ne ummak istersin?',
        kind: 'text',
        hint: 'Örn. kendimi daha iyi anlamak',
        max: 2000,
        long: true,
      },
    ],
  },
  {
    key: 'simdi',
    title: 'Şu sıralar hayatın',
    questions: [
      {
        key: 'important_events',
        text: 'Son dönemde yaşadığın önemli bir olay var mı?',
        kind: 'text',
        hint: 'Paylaşmak istersen. Bot bu konuyu kendiliğinden açmamaya çalışır.',
        max: 2000,
        long: true,
      },
      {
        key: 'life_conditions',
        text: 'Yaşam koşulların nasıl?',
        kind: 'text',
        hint: 'Örn. ailemle yaşıyorum',
        max: 2000,
        long: true,
      },
    ],
  },
  {
    key: 'temel',
    title: 'Temel bilgilerin',
    questions: [
      {
        key: 'age_range',
        text: 'Yaş aralığın',
        kind: 'choice',
        options: AGE_RANGES.map((range) => [range, range]),
      },
      {
        key: 'marital_status',
        text: 'Medeni durumun',
        kind: 'text',
        hint: 'Örn. bekâr, evli, ilişkisi var',
        max: 50,
      },
      {
        key: 'education_occupation',
        text: 'Eğitimin ya da mesleğin',
        kind: 'text',
        hint: 'Örn. üniversite öğrencisi',
        max: 200,
      },
    ],
  },
  {
    key: 'gunluk',
    title: 'Günlük hâlin',
    questions: [
      {
        key: 'test_hard_day',
        text: 'Zor bir günün sonunda ilk ne yapmak istersin?',
        kind: 'choice',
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
        kind: 'choice',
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
        kind: 'choice',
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
        kind: 'choice',
        options: [
          ['kolay', 'Kolay gelir'],
          ['konuya_gore', 'Konuya göre değişir'],
          ['zor', 'Zor gelir'],
          ['yazarak', 'Yazınca daha kolay gelir'],
        ],
      },
    ],
  },
  {
    key: 'konusma',
    title: 'Konuşurken',
    questions: [
      {
        key: 'test_explaining',
        text: 'Sana bir şey anlatılırken hangisini seversin?',
        kind: 'choice',
        options: [
          ['kisa', 'Kısa ve net olmasını'],
          ['ornekli', 'Örneklerle anlatılmasını'],
          ['ayrintili', 'Ayrıntılı olmasını'],
        ],
      },
      {
        key: 'preferred_style',
        text: 'Konuşurken sana ne daha iyi gelir?',
        kind: 'choice',
        options: [
          ['soru', 'Düşündüren sorular'],
          ['karisik', 'Fark etmez'],
        ],
      },
      {
        key: 'has_trusted_person',
        text: 'Hayatında zor anlarda güvendiğin biri var mı?',
        kind: 'choice',
        options: [
          ['evet', 'Evet'],
          ['hayir', 'Hayır'],
          ['emin_degilim', 'Emin değilim'],
        ],
      },
    ],
  },
]

// Yanıtlardan sunucuda kurulan okunur profil; yanıtsız bölümler gelmez.
export type ProfileText = { key: string; lines: string[] }[]

export const getProfileText = () => api<ProfileText>('/me/profile/text')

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
