import { useEffect, useState } from 'react';
import { AppLayout } from './components/layout';
import { LoginPage } from './components/auth';
import { useAuthStore } from './stores/authStore';
import { Loader2 } from 'lucide-react';
import { PublicScamList } from './components/scamcalls';

// The one page anyone can open without signing in: the approved scam list.
const PUBLIC_SCAM_LIST = window.location.pathname.replace(/\/+$/, '') === '/scam-list';

function App() {
  return PUBLIC_SCAM_LIST ? <PublicScamList /> : <SignedInApp />;
}

function SignedInApp() {
  const { isAuthenticated, checkAuth } = useAuthStore();
  const [isChecking, setIsChecking] = useState(true);

  useEffect(() => {
    const verifyAuth = async () => {
      await checkAuth();
      setIsChecking(false);
    };
    verifyAuth();
  }, [checkAuth]);

  if (isChecking) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-100 to-slate-200 dark:from-slate-900 dark:to-slate-800">
        <Loader2 className="w-8 h-8 text-blue-500 animate-spin" />
      </div>
    );
  }

  if (!isAuthenticated) {
    return <LoginPage onLoginSuccess={() => window.location.reload()} />;
  }

  return <AppLayout />;
}

export default App;
