import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { RouterProvider, createBrowserRouter } from 'react-router-dom';
import { App } from './App';
import './i18n';
import './styles.css';

const container = document.getElementById('root');
if (!container) throw new Error('Root element #root not found');

// A data router (one splat route around the app's own <Routes>), so that a page can ask before the
// user navigates away (`useBlocker`, the batch upload page).
const router = createBrowserRouter([{ path: '*', element: <App /> }]);

createRoot(container).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
