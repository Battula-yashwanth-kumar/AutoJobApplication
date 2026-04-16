import { useState } from 'react';
import Sidebar from './components/Sidebar';
import Dashboard from './components/Dashboard';
import Chat from './components/Chat';
import './index.css';

function App() {
  const [activeNav, setActiveNav] = useState('dashboard');
  const [refreshKey, setRefreshKey] = useState(0);

  const handleJobsMatched = () => {
    // Increment key to force Dashboard to re-fetch jobs from backend
    setRefreshKey(k => k + 1);
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#0f172a]">
      {/* Sidebar */}
      <Sidebar active={activeNav} onNav={setActiveNav} />

      {/* Main Content */}
      <div className="flex-1 overflow-y-auto">
        <Dashboard refreshKey={refreshKey} />
      </div>

      {/* Chat Panel */}
      <Chat onJobsMatched={handleJobsMatched} />
    </div>
  );
}

export default App;
