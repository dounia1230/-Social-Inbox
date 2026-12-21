"use client";
// Layout of every logged-in page: sidebar menu with counters, top bar, auth guard.

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ROLE } from "@/lib/format";
import { useApp } from "./providers";
import { Simulator } from "./Simulator";
import { Loading } from "./ui";

const NAV: { href: string; label: string; count?: "inbox" | "toValidate" | "spam"; section?: string }[] = [
  { href: "/", label: "Accueil" },
  { href: "/inbox/", label: "Boîte de réception", count: "inbox" },
  { href: "/inbox/?filter=to_validate", label: "À valider", count: "toValidate" },
  { href: "/spam/", label: "Spam", count: "spam" },
  { href: "/stats/", label: "Statistiques", section: "Pilotage" },
  { href: "/risk/", label: "Risque et politiques" },
  { href: "/categories/", label: "Catégories" },
  { href: "/reclassement/", label: "Reclassement" },
  { href: "/candidats/", label: "Candidats" },
  { href: "/channels/", label: "Canaux et équipe", section: "Configuration" },
];

export function Shell({ title, sub, children, actions }: {
  title: string; sub?: string; children: React.ReactNode; actions?: React.ReactNode;
}) {
  const { user, ready, logout, counters, live, theme, toggleTheme } = useApp();
  const pathname = usePathname();
  const router = useRouter();
  const [simulating, setSimulating] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (ready && !user) router.replace("/login/");
  }, [ready, user, router]);
  useEffect(() => setMenuOpen(false), [pathname]);

  if (!ready || !user) return <Loading />;

  return (
    <div className={`shell ${menuOpen ? "menu-open" : ""}`}>
      <aside className="side">
        <div className="brand">
          <div className="brand-mark"><Logo /></div> Social Inbox
        </div>
        <Suspense fallback={<nav className="nav" />}>
          <Nav counters={counters} />
        </Suspense>
        <div className="side-foot">
          <div className="who">
            {user.name}
            <small>{ROLE[user.role]} · {user.email}</small>
          </div>
          <div className={`live ${live ? "" : "off"}`}>
            <span className="dot" />
            {live ? "Temps réel actif" : "Mise à jour toutes les 5 s"}
          </div>
          <div className="row" style={{ marginTop: 10 }}>
            <button className="btn ghost" style={{ flex: 1 }} onClick={toggleTheme}>
              {theme === "light" ? "Mode sombre" : "Mode clair"}
            </button>
            <button className="btn ghost" style={{ flex: 1 }} onClick={logout}>Déconnexion</button>
          </div>
        </div>
      </aside>
      <main className="main">
        <div className="topbar">
          <button className="btn menu-btn" onClick={() => setMenuOpen((o) => !o)} aria-label="Menu">☰</button>
          <div style={{ minWidth: 0 }}>
            <h1>{title}</h1>
            {sub && <div className="sub">{sub}</div>}
          </div>
          <span className="spacer" />
          <div className="row">
            {actions}
            {user.role === "admin" && (
              <button className="btn primary" onClick={() => setSimulating(true)}>+ Simuler un message client</button>
            )}
          </div>
        </div>
        <div className="content">{children}</div>
      </main>
      {simulating && (
        <Simulator
          onClose={() => setSimulating(false)}
          onSent={(id) => {
            setSimulating(false);
            router.push(`/inbox/?id=${id}`);
          }}
        />
      )}
    </div>
  );
}

function Nav({ counters }: { counters: Record<"inbox" | "toValidate" | "spam", number> }) {
  const pathname = usePathname();
  const params = useSearchParams();
  const isActive = (href: string) => {
    const [path, query] = href.split("?");
    if (path !== pathname) return false;
    const filter = params.get("filter") ?? "";
    return query ? query === `filter=${filter}` : filter !== "to_validate";
  };
  return (
    <nav className="nav">
      {NAV.map((item) => (
        <div key={item.href}>
          {item.section && <div className="nav-section">{item.section}</div>}
          <Link href={item.href} className={isActive(item.href) ? "active" : ""}>
            <span>{item.label}</span>
            {item.count && (
              <span className={`count ${item.count === "toValidate" && counters.toValidate ? "hot" : ""}`}>
                {counters[item.count]}
              </span>
            )}
          </Link>
        </div>
      ))}
    </nav>
  );
}

export const Logo = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden>
    <path d="M3 7h18v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" fill="#fff" />
    <path d="M3 7l9 7 9-7" stroke="#4f46e5" strokeWidth="2" />
  </svg>
);
