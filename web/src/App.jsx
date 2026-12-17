import { useEffect, useState } from "react";

import { hasApi } from "./api.js";
import Board from "./screens/Board.jsx";
import Coordinator from "./screens/Coordinator.jsx";
import Organiser from "./screens/Organiser.jsx";
import SignIn from "./screens/SignIn.jsx";
import Volunteer from "./screens/Volunteer.jsx";
import { loadPerson, signIn, signOut } from "./session.js";
import { ROLE_WORD } from "./words.js";

const WORK = {
  coordinator: { tab: "My shelters", Screen: Coordinator },
  organiser: { tab: "My drop point", Screen: Organiser },
  volunteer: { tab: "My run", Screen: Volunteer },
};

export default function App() {
  const [person, setPerson] = useState(loadPerson);
  const [tab, setTab] = useState("work");
  const wide = useWide();

  if (!hasApi) {
    return (
      <main className="page narrow">
        <h1>Almost there</h1>
        <p>This page does not know where its API is. Set VITE_API_URL and build the web app again.</p>
      </main>
    );
  }
  if (!person) return <SignIn onStart={(who) => setPerson(signIn(who))} />;

  const { tab: workTab, Screen } = WORK[person.role];
  const change = () => {
    signOut();
    setPerson(null);
    setTab("work");
  };
  return (
    <>
      <header className="top">
        <p className="name">Blanket Run</p>
        <button type="button" className="person" onClick={change}>
          <b>{person.name}</b>
          <span>{ROLE_WORD[person.role]} · Change</span>
        </button>
      </header>
      <div className={wide ? "page both" : "page"}>
        {(wide || tab === "work") && (
          <main>
            <Screen person={person} />
          </main>
        )}
        {(wide || tab === "board") && (
          <section aria-label="Tonight">
            <Board />
          </section>
        )}
      </div>
      {!wide && (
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
