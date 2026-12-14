"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Download } from "lucide-react";
import { useLang } from "@/lib/lang";

interface InstallPromptEvent extends Event {
  prompt(): Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

const COPY = {
  en: {
    add: "Add to Home Screen",
    opening: "Opening…",
    ios: "In Safari, open Share (from the page menu if needed), choose Add to Home Screen, then tap Add.",
    other: "Open your browser menu and choose Add to Home screen or Install app.",
  },
  tl: {
    add: "Idagdag sa Home Screen",
    opening: "Binubuksan…",
    ios: "Sa Safari, buksan ang Share (sa menu ng pahina kung kailangan), piliin ang Add to Home Screen, at i-tap ang Add.",
    other: "Buksan ang menu ng browser at piliin ang Add to Home screen o Install app.",
  },
};

export default function AddToHomeScreen({ menuOpen }: { menuOpen: boolean }) {
  const { lang } = useLang();
  const copy = COPY[lang];
  const helpId = useId();
  const installPrompt = useRef<InstallPromptEvent | null>(null);
  const [installed, setInstalled] = useState(false);
  const [isIOS, setIsIOS] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [installing, setInstalling] = useState(false);

  useEffect(() => {
    const standalone = window.matchMedia("(display-mode: standalone)");
    const updateStandalone = () => setInstalled(standalone.matches ||
      (navigator as Navigator & { standalone?: boolean }).standalone === true);
    updateStandalone();
    setIsIOS(/iPad|iPhone|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1));

    const onPrompt = (event: Event) => {
      if (window.matchMedia("(max-width: 767px)").matches) event.preventDefault();
      installPrompt.current = event as InstallPromptEvent;
    };
    const onInstalled = () => {
      installPrompt.current = null;
      setInstalled(true);
    };
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    standalone.addEventListener("change", updateStandalone);
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
      standalone.removeEventListener("change", updateStandalone);
    };
  }, []);

  const install = async () => {
    const prompt = installPrompt.current;
    if (!prompt) {
      setShowHelp((value) => !value);
      return;
    }
    // Each browser event can be prompted only once, including after dismissal.
    installPrompt.current = null;
    setInstalling(true);
    try {
      await prompt.prompt();
      const { outcome } = await prompt.userChoice;
      if (outcome === "accepted") setInstalled(true);
      else setShowHelp(true);
    } catch {
      setShowHelp(true);
    } finally {
      setInstalling(false);
    }
  };

  if (installed) return null;

  return (
    <div className="border-t py-2" style={{ borderColor: "var(--color-border-subtle)" }}>
      <button
        type="button"
        onClick={install}
        disabled={installing}
        tabIndex={menuOpen ? 0 : -1}
        aria-expanded={showHelp}
        aria-controls={helpId}
        className="flex min-h-11 w-full items-center gap-2 rounded text-left font-mono text-xs disabled:opacity-60"
        style={{ color: "var(--color-accent)" }}
      >
        <Download size={16} aria-hidden="true" />
        {installing ? copy.opening : copy.add}
      </button>
      <div id={helpId} role="status" aria-live="polite">
        {showHelp && menuOpen && (
          <p className="pb-2 text-xs leading-relaxed" style={{ color: "var(--color-text-secondary)" }}>
            {isIOS ? copy.ios : copy.other}
          </p>
        )}
      </div>
    </div>
  );
}
