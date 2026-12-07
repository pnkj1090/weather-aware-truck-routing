import { useEffect, useId, useRef, useState } from 'react';
import { ApiClientError } from '../../services/api';
import { searchLocations } from '../../services/routeApi';
import type { LocationSuggestion } from '../../types/api';

interface LocationAutocompleteProps {
  id: string;
  label: string;
  placeholder: string;
  selectedLocation: LocationSuggestion | null;
  onSelect: (location: LocationSuggestion | null) => void;
  error?: string;
}

const DEBOUNCE_MS = 300;
const MIN_QUERY_LENGTH = 2;

export function LocationAutocomplete({
  id,
  label,
  placeholder,
  selectedLocation,
  onSelect,
  error,
}: LocationAutocompleteProps) {
  const [inputValue, setInputValue] = useState<string>(selectedLocation?.label ?? '');
  const [suggestions, setSuggestions] = useState<LocationSuggestion[]>([]);
  const [isOpen, setIsOpen] = useState<boolean>(false);
  const [isSearching, setIsSearching] = useState<boolean>(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [activeIndex, setActiveIndex] = useState<number>(-1);
  const [hasSearched, setHasSearched] = useState<boolean>(false);

  const containerRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const requestSeqRef = useRef<number>(0);

  const listboxId = useId();
  const errorId = useId();
  const statusId = useId();

  // Keep visible input synchronized if parent clears or updates selection externally
  useEffect(() => {
    if (selectedLocation) {
      setInputValue(selectedLocation.label);
    }
  }, [selectedLocation]);

  // Close dropdown when clicking outside
  useEffect(() => {
    function handleOutsideClick(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false);
        setActiveIndex(-1);
      }
    }
    document.addEventListener('mousedown', handleOutsideClick);
    return () => {
      document.removeEventListener('mousedown', handleOutsideClick);
    };
  }, []);

  // Cleanup active request on unmount
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  // Debounced autocomplete search when typing unselected text
  useEffect(() => {
    const trimmed = inputValue.trim();

    if (selectedLocation && trimmed === selectedLocation.label) {
      return;
    }

    if (trimmed.length < MIN_QUERY_LENGTH) {
      abortRef.current?.abort();
      setSuggestions([]);
      setIsSearching(false);
      setSearchError(null);
      setHasSearched(false);
      setIsOpen(false);
      return;
    }

    const seq = ++requestSeqRef.current;
    const timer = window.setTimeout(() => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setIsSearching(true);
      setSearchError(null);
      setIsOpen(true);

      searchLocations(trimmed, 5, controller.signal)
        .then((res) => {
          if (seq !== requestSeqRef.current) {
            return;
          }
          setSuggestions(res.suggestions);
          setHasSearched(true);
          setActiveIndex(res.suggestions.length > 0 ? 0 : -1);
          setIsSearching(false);
        })
        .catch((err: unknown) => {
          if (err instanceof DOMException && err.name === 'AbortError') {
            return;
          }
          if (seq !== requestSeqRef.current) {
            return;
          }
          setSuggestions([]);
          setHasSearched(true);
          setIsSearching(false);
          if (err instanceof ApiClientError) {
            setSearchError(err.message);
          } else {
            setSearchError('Unable to fetch location suggestions.');
          }
        });
    }, DEBOUNCE_MS);

    return () => {
      window.clearTimeout(timer);
    };
  }, [inputValue, selectedLocation]);

  function commitSelection(location: LocationSuggestion) {
    abortRef.current?.abort();
    requestSeqRef.current += 1;
    setInputValue(location.label);
    setSuggestions([]);
    setIsSearching(false);
    setSearchError(null);
    setHasSearched(false);
    setIsOpen(false);
    setActiveIndex(-1);
    onSelect(location);
  }

  function handleInputChange(nextValue: string) {
    setInputValue(nextValue);
    if (selectedLocation && nextValue !== selectedLocation.label) {
      onSelect(null);
    }
  }

  function handleClear() {
    abortRef.current?.abort();
    requestSeqRef.current += 1;
    setInputValue('');
    setSuggestions([]);
    setIsSearching(false);
    setSearchError(null);
    setHasSearched(false);
    setIsOpen(false);
    setActiveIndex(-1);
    onSelect(null);
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (!isOpen && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
      if (suggestions.length > 0) {
        setIsOpen(true);
        setActiveIndex(0);
      }
      return;
    }

    if (!isOpen) {
      return;
    }

    if (event.key === 'ArrowDown') {
      event.preventDefault();
      if (suggestions.length > 0) {
        setActiveIndex((prev) => (prev + 1) % suggestions.length);
      }
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (suggestions.length > 0) {
        setActiveIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1));
      }
    } else if (event.key === 'Enter') {
      if (activeIndex >= 0 && activeIndex < suggestions.length) {
        event.preventDefault();
        const chosen = suggestions[activeIndex];
        if (chosen) {
          commitSelection(chosen);
        }
      }
    } else if (event.key === 'Escape') {
      event.preventDefault();
      setIsOpen(false);
      setActiveIndex(-1);
    }
  }

  const activeOptionId =
    isOpen && activeIndex >= 0 && suggestions[activeIndex]
      ? `${listboxId}-option-${activeIndex}`
      : undefined;

  return (
    <div ref={containerRef} className="relative">
      <div className="flex items-center justify-between gap-2">
        <label htmlFor={id} className="block text-sm font-medium text-slate-800">
          {label} <span className="text-red-600" aria-hidden="true">*</span>
        </label>
        {selectedLocation && (
          <span className="text-xs font-medium text-emerald-700">
            Selected ({selectedLocation.latitude.toFixed(3)}, {selectedLocation.longitude.toFixed(3)})
          </span>
        )}
      </div>

      <div className="relative mt-1.5">
        <input
          id={id}
          type="text"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={isOpen}
          aria-controls={listboxId}
          aria-activedescendant={activeOptionId}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? errorId : statusId}
          value={inputValue}
          onChange={(e) => handleInputChange(e.target.value)}
          onKeyDown={handleKeyDown}
          onFocus={() => {
            if (suggestions.length > 0 && !selectedLocation) {
              setIsOpen(true);
            }
          }}
          placeholder={placeholder}
          autoComplete="off"
          className={`block w-full rounded-lg border bg-white py-2.5 pl-3.5 pr-16 text-sm text-slate-900 placeholder:text-slate-400 transition ${
            error
              ? 'border-red-500 focus:border-red-600'
              : selectedLocation
                ? 'border-emerald-500 bg-emerald-50/20'
                : 'border-slate-300 focus:border-blue-600'
          }`}
        />

        <div className="absolute inset-y-0 right-2 flex items-center gap-1.5">
          {isSearching && (
            <span
              className="h-4 w-4 animate-spin rounded-full border-2 border-blue-600 border-t-transparent"
              aria-hidden="true"
            />
          )}
          {inputValue && (
            <button
              type="button"
              onClick={handleClear}
              aria-label={`Clear ${label}`}
              className="rounded px-1.5 py-0.5 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800"
            >
              Clear
            </button>
          )}
        </div>
      </div>

      <p id={statusId} className="mt-1 text-xs text-slate-500">
        {selectedLocation
          ? `ID: ${selectedLocation.location_id}`
          : 'Type at least 2 characters and select a suggested location.'}
      </p>

      {error && (
        <p id={errorId} role="alert" className="mt-1 text-xs font-medium text-red-700">
          {error}
        </p>
      )}

      {isOpen && (
        <div className="absolute z-20 mt-1 w-full rounded-lg border border-slate-200 bg-white shadow-lg">
          {isSearching && suggestions.length === 0 && (
            <div className="px-3.5 py-3 text-xs text-slate-600">
              Searching locations…
            </div>
          )}

          {searchError && (
            <div role="alert" className="px-3.5 py-3 text-xs font-medium text-red-700">
              {searchError}
            </div>
          )}

          {!isSearching && !searchError && hasSearched && suggestions.length === 0 && (
            <div className="px-3.5 py-3 text-xs text-slate-600">
              No matching locations found. Try adding a city, state, or postal code.
            </div>
          )}

          {suggestions.length > 0 && (
            <ul
              id={listboxId}
              role="listbox"
              aria-label={`${label} suggestions`}
              className="max-h-64 divide-y divide-slate-100 overflow-y-auto py-1"
            >
              {suggestions.map((item, idx) => {
                const isActive = idx === activeIndex;
                const addressMeta = [
                  item.address.locality,
                  item.address.region_a || item.address.region,
                  item.address.country_a || item.address.country,
                ]
                  .filter(Boolean)
                  .join(', ');

                return (
                  <li
                    key={item.location_id}
                    id={`${listboxId}-option-${idx}`}
                    role="option"
                    aria-selected={isActive}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      commitSelection(item);
                    }}
                    onMouseEnter={() => setActiveIndex(idx)}
                    className={`cursor-pointer px-3.5 py-2.5 text-sm transition ${
                      isActive ? 'bg-blue-50 text-slate-950' : 'text-slate-800 hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium">{item.label}</span>
                      <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium uppercase text-slate-600">
                        {item.layer}
                      </span>
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                      {addressMeta && <span>{addressMeta}</span>}
                      <span>
                        ({item.latitude.toFixed(4)}, {item.longitude.toFixed(4)})
                      </span>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
