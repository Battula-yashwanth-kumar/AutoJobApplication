import { useState } from 'react';
import Sidebar from './components/Sidebar';
import Dashboard from './components/Dashboard';
import Chat from './components/Chat';
import ApplicationTracker from './components/ApplicationTracker';
import AccountManager from './components/AccountManager';
import ApplyControl from './components/ApplyControl';
import './index.css';

function App() {
  const [activeNav, setActiveNav] = useState('dashboard');
  const [refreshKey, setRefreshKey] = useState(0);

  const handleJobsMatched = () => {
    setRefreshKey(k => k + 1);
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#0f172a]">
      {/* Sidebar */}
      <Sidebar active={activeNav} onNav={setActiveNav} />

      {/* Main Content */}
      <div className="flex-1 overflow-y-auto">
        {activeNav === 'applications' ? <ApplicationTracker /> :
         activeNav === 'settings'     ? <AccountManager />     :
         activeNav === 'apply'        ? <ApplyControl />        :
         <Dashboard refreshKey={refreshKey} />}
      </div>

      {/* Chat Panel */}
      <Chat onJobsMatched={handleJobsMatched} />
    </div>
  );
}

export default App;
