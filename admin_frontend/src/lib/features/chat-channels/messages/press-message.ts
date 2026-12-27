// A press anywhere on a message's bubble, for what isn't something of its own: its links and buttons keep their press,
// and selecting its words (or letting go of a selection) is no press.
const OWN_PRESS = 'a, button, input, summary, [role="button"]';

/** `onpress` is told whether it was a finger's: a touch screen has no hover to show a message's actions with. */
export function pressMessage(onpress: (touch: boolean) => void) {
  return (el: HTMLElement) => {
    let selecting = false;
    let touch = false;
    const hasSelection = () => !!window.getSelection()?.toString();
    // Read before the browser drops the selection
    const down = (e: PointerEvent) => {
      selecting = hasSelection();
      touch = e.pointerType === 'touch';
    };
    const click = (e: MouseEvent) => {
      if (selecting || hasSelection() || (e.target as Element).closest(OWN_PRESS)) return;
      onpress(touch);
    };
    el.addEventListener('pointerdown', down);
    el.addEventListener('click', click);
    return () => {
      el.removeEventListener('pointerdown', down);
      el.removeEventListener('click', click);
    };
  };
}
