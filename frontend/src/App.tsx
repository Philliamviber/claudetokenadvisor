import { BrowserRouter, Routes, Route } from 'react-router-dom';
import Nav from './components/Nav';
import Dashboard from './pages/Dashboard';
import Sessions from './pages/Sessions';
import PromptList from './pages/PromptList';
import PromptDetail from './pages/PromptDetail';
import Stats from './pages/Stats';
import SettingsPage from './pages/SettingsPage';
import Advisor from './pages/Advisor';
import Timeline from './pages/Timeline';

export default function App() {
  return (
    <BrowserRouter>
      <Nav />
      <main style={{ flex: 1 }}>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/sessions" element={<Sessions />} />
          <Route path="/prompts" element={<PromptList />} />
          <Route path="/prompts/:id" element={<PromptDetail />} />
          <Route path="/stats" element={<Stats />} />
          <Route path="/advisor" element={<Advisor />} />
          <Route path="/timeline" element={<Timeline />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </main>
    </BrowserRouter>
  );
}
