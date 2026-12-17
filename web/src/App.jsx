import { useEffect, useState, useSyncExternalStore } from "react";

import Board from "./screens/Board.jsx";
import Coordinator from "./screens/Coordinator.jsx";
import DemoSignIn from "./screens/DemoSignIn.jsx";
import Organiser from "./screens/Organiser.jsx";
import { ChooseRole, NewPassword, NoRole, SignIn } from "./screens/SignIn.jsx";
import Volunteer from "./screens/Volunteer.jsx";
import { session } from "./session.js";
import { settingsProblems } from "./settings.js";
import { ROLE_WORD } from "./words.js";

// A donor has nothing to do here: they only see the live board.
const WORK = {
  coordinator: { tab: "My shelters", Screen: Coordinator },
  organiser: { tab: "My drop point", Screen: Organiser },
  volunteer: { tab: "My run", Screen: Volunteer },
};

export default function App() {
  return settingsProblems.length ? <AlmostThere /> : <SignedInOrNot />;
}

function SignedInOrNot() {
  const { step, person, note } = useSyncExternalStore(session.subscribe, session.state);
  const ready = step === "ready";
  return (
    <>
      {/* If the sign-in runs out, the page stays as it is, under the sign-in screen. Someone else who
          signs in gets a new page. */}
      {person?.role && (
        <div inert={!ready}>
          <Page key={`${person.id} ${person.role}`} person={person} />
        </div>
      )}
      {!ready && (
        <div className={person?.role ? "over" : undefined}>
          <Entrance step={step} person={person} note={note} />
        </div>
      )}
    </>
  );
}

function Entrance({ step, person, note }) {
  if (step === "starting") return <p className="page hint">One moment…</p>;
  if (step === "offline") return <Offline />;
  if (step === "chooseRole") return <ChooseRole person={person} />;
  if (step === "noRole") return <NoRole />;
  if (step === "newPassword") return <NewPassword />;
  return session.demo ? <DemoSignIn /> : <SignIn person={person} note={note} />;
}

function Page({ person }) {
  const [tab, setTab] = useState("work");
  const wide = useWide();
  const { tab: workTab, Screen } = WORK[person.role] ?? {};
  return (
    <>
      <header className="top">
        <p className="name">Blanket Run</p>
        <Account person={person} />
      </header>
      <div className={wide && Screen ? "page both" : "page"}>
        {Screen && (wide || tab === "work") && (
          <main>
            <Screen person={person} />
          </main>
        )}
        {(wide || !Screen || tab === "board") && (
          <section aria-label="Tonight">
            <Board />
          </section>
        )}
      </div>
      {Screen && !wide && (
        <nav className="tabs">
          <button type="button" aria-current={tab === "work" ? "page" : undefined} onClick={() => setTab("work")}>
            {workTab}
          </button>
          <button type="button" aria-current={tab === "board" ? "page" : undefined} onClick={() => setTab("board")}>
            Tonight
          </button>
        </nav>
      )}
    </>
  );
}

/** Who is signed in. A tap shows how to leave, so that nobody signs out by accident at night. */
function Account({ person }) {
  const [open, setOpen] = useState(false);
  const role = ROLE_WORD[person.role];
  if (session.demo) {
    return (
      <button type="button" className="person" onClick={session.signOut}>
        <b>{person.name}</b>
        <span>{role} · Change</span>
      </button>
    );
  }
  return (
    <>
      <button type="button" className="person" aria-expanded={open} onClick={() => setOpen(!open)}>
        <b>{person.name}</b>
        <span>{role} · Account</span>
      </button>
      {open && (
        <div className="account">
          {person.roles
            .filter((other) => other !== person.role)
            .map((other) => (
              <button key={other} type="button" className="quiet" onClick={() => session.pickRole(other)}>
                Go on as {ROLE_WORD[other].toLowerCase()}
              </button>
            ))}
          <button type="button" className="quiet" onClick={session.signOut}>
            Sign out
          </button>
        </div>
      )}
    </>
  );
}

function AlmostThere() {
  return (
    <main className="page narrow">
      <h1>Almost there</h1>
      <p>This page was built without everything it needs:</p>
      <ul className="problems">
        {settingsProblems.map((problem) => (
          <li key={problem}>{problem}</li>
        ))}
      </ul>
      <p>The README says where to find the values. Then build the web app again.</p>
    </main>
  );
}

function Offline() {
  useEffect(() => {
    window.addEventListener("online", session.start);
    return () => window.removeEventListener("online", session.start);
  }, []);
  return (
    <main className="page narrow signin">
      <p className="name">Blanket Run</p>
      <h1>No connection</h1>
      <p>We cannot check your sign-in right now. You are not signed out.</p>
      <button type="button" className="do" onClick={session.start}>
        Try again
      </button>
    </main>
  );
}

/** On a wide screen the live board stands next to the work. On a phone there are two tabs. */
function useWide() {
  const query = "(min-width: 60rem)";
  const [wide, setWide] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const update = () => setWide(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return wide;
}
