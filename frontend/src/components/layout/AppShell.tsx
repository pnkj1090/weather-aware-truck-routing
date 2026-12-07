import type { ReactNode } from 'react';
import { Header } from './Header';
import type { WeatherAttribution } from '../../types/api';
import type { ConnectionState } from '../../types/health';

interface AppShellProps {
  connectionState: ConnectionState;
  onRefreshHealth: () => void;
  hasResults: boolean;
  attribution?: WeatherAttribution | null;
  children: ReactNode;
}

export function AppShell({
  connectionState,
  onRefreshHealth,
  hasResults,
  attribution,
  children,
}: AppShellProps) {
  const attrText = attribution?.attribution || 'Weather data by Open-Meteo.com';
  const attrUrl = attribution?.attribution_url || 'https://open-meteo.com/';

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-blue-700 focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-white"
      >
        Skip to main content
      </a>

      <Header
        connectionState={connectionState}
        onRefreshHealth={onRefreshHealth}
        hasResults={hasResults}
      />

      <main
        id="main-content"
        tabIndex={-1}
        className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8"
      >
        {children}
      </main>

      <footer className="border-t border-slate-200 bg-white py-4 text-xs text-slate-600">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 sm:px-6 lg:px-8">
          <p className="font-medium text-slate-700">
            Weather-Aware Truck Routing · Commercial HGV Safety Planning
          </p>
          <p>
            <a
              href={attrUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-blue-700 underline underline-offset-2 hover:text-blue-900"
            >
              {attrText}
            </a>
          </p>
        </div>
      </footer>
    </div>
  );
}
