"use client";
// Layout of every logged-in page: sidebar menu with counters, top bar, auth guard.

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ROLE } from "@/lib/format";
import { useApp } from "./providers";
import { Simulator } from "./Simulator";
import { Loading } from "./ui";

const NAV: { href: string; label: string; count?: "inbox" | "toValidate" | "spam"; section?: string; adminOnly?: boolean }[] = [
  { href: "/", label: "Accueil" },
  { href: "/inbox/", label: "Boîte de réception", count: "inbox" },
  { href: "/inbox/?filter=to_validate", label: "À valider", count: "toValidate" },
  { href: "/spam/", label: "Spam", count: "spam" },
  { href: "/stats/", label: "Statistiques", section: "Pilotage" },
  { href: "/risk/", label: "Risque et politiques" },
  { href: "/categories/", label: "Catégories" },
  { href: "/reclassement/", label: "Reclassement" },
  { href: "/candidats/", label: "Candidats", adminOnly: true },
  { href: "/channels/", label: "Canaux et équipe", section: "Configuration" },
];

export function Shell({ title, sub, children, actions, workspace }: {
  title: string; sub?: string; children: React.ReactNode; actions?: React.ReactNode; workspace?: boolean;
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
      <aside className="side" id="workspace-navigation">
        <Brand />
        <div className={`live rail-live ${live ? "" : "off"}`}>
          <span className="dot" />
          {live ? "Temps réel actif" : "Actualisation toutes les 5 s"}
        </div>
        <Suspense fallback={<nav className="nav" />}>
          <Nav counters={counters} isAdmin={user.role === "admin"} />
        </Suspense>
        <div className="side-foot">
          <div className="rail-user">
            <span className="rail-avatar" aria-hidden="true">{user.name.slice(0, 2).toUpperCase()}</span>
            <div className="who">{user.name}<small>{ROLE[user.role]}</small></div>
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
          <button className="btn menu-btn" onClick={() => setMenuOpen((o) => !o)} aria-label="Menu"
            aria-controls="workspace-navigation" aria-expanded={menuOpen}>☰</button>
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
        <div className={workspace ? "content workspace-content" : "content"}>{children}</div>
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

function Nav({ counters, isAdmin }: { counters: Record<"inbox" | "toValidate" | "spam", number>; isAdmin: boolean }) {
  const pathname = usePathname();
  const params = useSearchParams();
  const isActive = (href: string) => {
    const [path, query] = href.split("?");
    if (path !== pathname) return false;
    const filter = params.get("filter") ?? "";
    return query ? query === `filter=${filter}` : filter !== "to_validate";
  };
  return (
    <nav className="nav" aria-label="Navigation principale">
      {NAV.filter((item) => !item.adminOnly || isAdmin).map((item) => (
        <div key={item.href}>
          {item.section && <div className="nav-section">{item.section}</div>}
          <Link href={item.href} className={isActive(item.href) ? "active" : ""}
            aria-current={isActive(item.href) ? "page" : undefined}>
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

export const Brand = () => (
  <div className="brand">
    <span className="brand-mark" aria-hidden="true">SI</span>
    <span>Social<span className="brand-accent"> Inbox</span></span>
  </div>
);
