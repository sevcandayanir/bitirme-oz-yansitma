import { useCallback, useState } from 'react'
import { tokenStore } from './api/client'
import { Arrival } from './components/Arrival'
import { AuthScreen } from './components/AuthScreen'
import { ChatScreen } from './components/ChatScreen'
import { ProfileScreen } from './components/ProfileScreen'

type View = 'chat' | 'onboarding' | 'profile'

function App() {
  const [token, setToken] = useState(tokenStore.get())
  const [view, setView] = useState<View>('chat')
  const [arriving, setArriving] = useState(false) // giriş animasyonu oynuyor mu
  const [freshLogin, setFreshLogin] = useState(false) // girişten sonra karşılamalı sohbet açılır
  const [accountDeleted, setAccountDeleted] = useState(false)

  const handleAuthenticated = (newToken: string, isNewUser: boolean) => {
    tokenStore.set(newToken)
    setToken(newToken)
    setFreshLogin(true)
    setAccountDeleted(false)
    // Cihazında "hareketi azalt" açık olanlara gösterilmez.
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    setArriving(!isNewUser && !reduced)
    window.scrollTo(0, 0)
    setView(isNewUser ? 'onboarding' : 'chat')
  }

  const endFreshLogin = useCallback(() => setFreshLogin(false), [])
  const endArrival = useCallback(() => setArriving(false), [])

  const handleLogout = () => {
    tokenStore.clear()
    setToken(null)
    setArriving(false)
  }

  const handleAccountDeleted = () => {
    handleLogout()
    setAccountDeleted(true)
    window.scrollTo(0, 0) // profil sayfasının altındaki düğmeden gelindi
  }

  if (!token) {
    return <AuthScreen onAuthenticated={handleAuthenticated} accountDeleted={accountDeleted} />
  }
  return (
    <>
      <div inert={arriving}>
        {view === 'chat' ? (
          <ChatScreen
            freshLogin={freshLogin}
            onStarted={endFreshLogin}
            onLogout={handleLogout}
            onOpenProfile={() => setView('profile')}
          />
        ) : (
          <ProfileScreen
            mode={view === 'onboarding' ? 'onboarding' : 'edit'}
            onDone={() => setView('chat')}
            onAccountDeleted={handleAccountDeleted}
          />
        )}
      </div>
      {arriving && <Arrival onDone={endArrival} />}
    </>
  )
}

export default App
