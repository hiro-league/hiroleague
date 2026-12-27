// A press anywhere on a message's bubble, for what isn't something of its own: its links and buttons keep their press,
// and selecting its words (or letting go of a selection) is no press.
const OWN_PRESS = 'a, button, input, summary, [role="button"]';

export function pressMessage(onpress: () => void) {
  return (el: HTMLElement) => {
    let selecting = false;
    const hasSelection = () => !!window.getSelection()?.toString();
    // Read before the browser drops the selection
    const down = () => (selecting = hasSelection());
    const click = (e: MouseEvent) => {
      if (selecting || hasSelection() || (e.target as Element).closest(OWN_PRESS)) return;
      onpress();
    };
    el.addEventListener('pointerdown', down);
    el.addEventListener('click', click);
    return () => {
      el.removeEventListener('pointerdown', down);
      el.removeEventListener('click', click);
    };
  };
}
