import type { Metadata } from "next";

export const metadata: Metadata = { title: "Privacy — DevPilot" };

const SECTIONS: { title: string; body: string[] }[] = [
  {
    title: "What DevPilot is",
    body: [
      "DevPilot is a personal portfolio project, not a commercial service. The hosted site is a read-only showcase of recorded agent runs.",
    ],
  },
  {
    title: "What we store",
    body: [
      "Your email address, and either a password hash (never the password itself) or, if you sign in with Google, your Google account ID. We receive only your email and basic profile from Google; we never see your Google password.",
      "An audit log of security events such as sign-ins and password resets, including the IP address they came from.",
      "Anything you create in the app, such as projects and tasks.",
    ],
  },
  {
    title: "How it is used",
    body: [
      "Only to sign you in, keep your account secure, and send emails you ask for, such as password resets. Nothing is sold or shared with advertisers, and the site uses no analytics or tracking cookies. Your session token is kept in your browser's local storage and is removed when you log out.",
    ],
  },
  {
    title: "Where it lives",
    body: [
      "The web app is hosted on Vercel, the API on Render, the database on Neon, and emails are sent through Resend.",
    ],
  },
  {
    title: "Deleting your data",
    body: [
      "To have your account and its data deleted, open an issue on the project's GitHub repository or contact the maintainer listed there.",
    ],
  },
];

export default function PrivacyPage() {
  return (
    <article className="mx-auto max-w-2xl space-y-8">
      <header className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight">Privacy</h1>
        <p className="text-sm text-muted-foreground">Last updated 19 December 2026.</p>
      </header>
      {SECTIONS.map((s) => (
        <section key={s.title} className="space-y-2">
          <h2 className="text-lg font-semibold">{s.title}</h2>
          {s.body.map((p) => (
            <p key={p} className="leading-relaxed text-muted-foreground">
              {p}
            </p>
          ))}
        </section>
      ))}
      <p className="text-sm text-muted-foreground">
        Source:{" "}
        <a
          href="https://github.com/krish1809/devpilot"
          target="_blank"
          rel="noreferrer"
          className="text-primary hover:underline"
        >
          github.com/krish1809/devpilot
        </a>
      </p>
    </article>
  );
}
