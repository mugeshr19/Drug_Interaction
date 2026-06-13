import { ArrowLeftRight, Loader2, Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { searchDrugs } from "../api/client";

function useDrugSearch(value) {
  const [suggestions, setSuggestions] = useState([]);
  const [loading, setLoading] = useState(false);
  const timer = useRef(null);

  useEffect(() => {
    clearTimeout(timer.current);
    if (value.trim().length < 2) { setSuggestions([]); return; }
    setLoading(true);
    timer.current = setTimeout(async () => {
      try {
        const data = await searchDrugs(value);
        setSuggestions(data);
      } catch {
        setSuggestions([]);
      } finally {
        setLoading(false);
      }
    }, 280);
    return () => clearTimeout(timer.current);
  }, [value]);

  return { suggestions, loading };
}

function DrugInput({ label, value, onChange, placeholder, id }) {
  const { suggestions, loading } = useDrugSearch(value);
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(-1);
  const inputRef = useRef(null);
  const listRef  = useRef(null);

  // Open dropdown when we have suggestions
  useEffect(() => {
    setOpen(suggestions.length > 0);
    setCursor(-1);
  }, [suggestions]);

  const select = (drug) => {
    onChange(drug.name);
    setOpen(false);
    setSuggestions([]);
  };

  const handleKey = (e) => {
    if (!open) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setCursor((c) => Math.min(c + 1, suggestions.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setCursor((c) => Math.max(c - 1, 0));
    } else if (e.key === "Enter" && cursor >= 0) {
      e.preventDefault();
      select(suggestions[cursor]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  // Scroll highlighted item into view
  useEffect(() => {
    if (cursor >= 0 && listRef.current) {
      listRef.current.children[cursor]?.scrollIntoView({ block: "nearest" });
    }
  }, [cursor]);

  return (
    <div className="relative flex-1">
      <label htmlFor={id} className="section-label block">
        {label}
      </label>
      <div className="relative">
        <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-clinical-500" />
        <input
          ref={inputRef}
          id={id}
          type="text"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKey}
          onFocus={() => suggestions.length > 0 && setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 180)}
          placeholder={placeholder}
          className="input-base pl-8 pr-8"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-haspopup="listbox"
        />
        {/* Right-side: spinner or clear */}
        <div className="absolute right-2.5 top-1/2 -translate-y-1/2">
          {loading ? (
            <Loader2 size={13} className="animate-spin text-clinical-500" />
          ) : value ? (
            <button
              type="button"
              onMouseDown={(e) => { e.preventDefault(); onChange(""); }}
              className="text-clinical-500 hover:text-clinical-white"
              aria-label="Clear"
            >
              <X size={13} />
            </button>
          ) : null}
        </div>
      </div>

      {/* Dropdown */}
      {open && (
        <ul
          ref={listRef}
          role="listbox"
          className="absolute z-30 mt-1 max-h-52 w-full overflow-auto rounded-lg border border-navy-600 bg-navy-800 py-1 shadow-lg animate-slide-down"
        >
          {suggestions.map((drug, i) => (
            <li
              key={drug.name}
              role="option"
              aria-selected={i === cursor}
              onMouseDown={() => select(drug)}
              onMouseEnter={() => setCursor(i)}
              className={`flex cursor-pointer items-center justify-between px-3 py-2 text-sm transition-colors ${
                i === cursor ? "bg-navy-700" : "hover:bg-navy-700"
              }`}
            >
              <span className="font-mono font-medium text-clinical-white">
                {drug.name}
              </span>
              <span className="ml-3 shrink-0 text-[10px] text-clinical-500">
                {drug.drug_class}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * DrugSearchBar
 * Props:
 *   drugA, drugB     — current values
 *   onChangeA/B      — setters
 *   onSubmit         — () => void
 *   loading          — boolean
 */
export default function DrugSearchBar({ drugA, drugB, onChangeA, onChangeB, onSubmit, loading }) {
  const canSubmit = drugA.trim().length > 0 && drugB.trim().length > 0 && !loading;

  const swap = () => {
    const tmp = drugA;
    onChangeA(drugB);
    onChangeB(tmp);
  };

  return (
    <form
      onSubmit={(e) => { e.preventDefault(); if (canSubmit) onSubmit(); }}
      className="space-y-3"
    >
      <div className="flex items-end gap-2">
        <DrugInput
          id="drug-a"
          label="Drug A"
          value={drugA}
          onChange={onChangeA}
          placeholder="e.g. Warfarin"
        />

        {/* Swap button */}
        <button
          type="button"
          onClick={swap}
          className="mb-0.5 flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-lg border border-navy-600 bg-navy-700 text-clinical-400 transition-all hover:border-accent hover:text-accent active:scale-90"
          aria-label="Swap drugs"
          title="Swap Drug A ↔ Drug B"
        >
          <ArrowLeftRight size={15} />
        </button>

        <DrugInput
          id="drug-b"
          label="Drug B"
          value={drugB}
          onChange={onChangeB}
          placeholder="e.g. Aspirin"
        />
      </div>

      <button type="submit" disabled={!canSubmit} className="btn-primary w-full">
        {loading ? (
          <>
            <Loader2 size={15} className="animate-spin" />
            Analysing interaction…
          </>
        ) : (
          <>
            <Search size={15} />
            Check Interaction
          </>
        )}
      </button>
    </form>
  );
}
