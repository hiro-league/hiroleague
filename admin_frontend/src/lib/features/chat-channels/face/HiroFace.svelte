<script lang="ts">
  // Hiro Row 1 - Body, phase 2: Hiro's one face, drawn once by the app's shell over every page. It follows
  // the conversation by itself, and notices the mouse: it looks at it now and then, watches it closely when it comes
  // near, blinks at a click, and swings as it is carried. Floating, it is dragged by its face, resized from its corner,
  // and put back to its default size and place; the mouse wheel makes the head smaller or bigger inside its frame,
  // within a range. Its buttons sit on a see-through bar, and the head is drawn below it. Docked, it lies over the
  // chat window's top or the chat page's card; made small, it is a live icon in the top bar, which pops it back up.
  // Full screen and back from any of them. The strip on top of the head says what Hiro is doing, and a reply's words
  // show under the head as a film's subtitles, one sentence at a time. While a message is said it can be paused (its
  // voice) and stopped here, whatever page is open.
  // Built from: a new piece (closest: a picture-in-picture window); shadcn's Button.
  import { onMount } from 'svelte';
  import { fade } from 'svelte/transition';
  import {
    Maximize2,
    Minimize2,
    Minus,
    MoveDiagonal2,
    PanelTop,
    Pause,
    PictureInPicture2,
    Play,
    RotateCcw,
    Square,
    SquareDashed,
    Wallpaper
  } from '@lucide/svelte';
  import { chatOverlay } from '$lib/features/chat-channels/overlay/chat-overlay-store.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { mountFace } from '$lib/features/hiro-face/body/mount.js';
  import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
  import { voicePlayer } from '$lib/features/chat-channels/voice-player.svelte';
  import { cn } from '$lib/utils';
  import { stripText } from './face-doing';
  import { createFaceDriver } from './face-driver.svelte';
  import { faceDock } from './face-dock.svelte';
  import { FACE_RATIO, placeFloat } from './face-float';

  type Props = {
    ctrl: ChatChannelsPageController;
    /** The character's photo, shown when its body can't be drawn. */
    photoSrc: string | null;
  };

  let { ctrl, photoSrc }: Props = $props();

  const BODY_URL = '/characters/hiro/body/';
  /** The buttons' see-through bar over the top of the face (px; Tailwind's h-9): the head is drawn below it. */
  const BAR = 36;

  type Face = Awaited<ReturnType<typeof mountFace>>;
  let host = $state<HTMLDivElement | null>(null);
  let frame = $state<HTMLDivElement | null>(null);
  let face = $state<Face | null>(null);
  let failed = $state(false);
  let full = $state(false);
  // The page's own width and height, without the window's scrollbars: a face kept inside the window stays out from
  // under them.
  let winW = $state(1280);
  let winH = $state(800);
  function measure() {
    winW = document.documentElement.clientWidth;
    winH = document.documentElement.clientHeight;
  }
  let spotRect = $state<DOMRect | null>(null);

  // svelte-ignore state_referenced_locally -- the driver reads the controller through its getters.
  const driver = createFaceDriver(
    ctrl,
    {
      feeling: (f, holdSeconds) => face?.setExpression(f.name, f.strength, holdSeconds),
      strip: (sign) => face?.showStripSign(sign),
      say: (beats) => face?.say(beats),
      voice: (level) => face?.setVoice(level),
      act: (h, during) => face?.act(h.name, h.strength, { during }) ?? 0
    },
    () => subtitleChars
  );

  // Follows the spot it lies over, every frame while it has one: the chat window opens, slides and resizes.
  $effect(() => {
    const spot = faceDock.spot;
    if (!spot) {
      spotRect = null;
      return;
    }
    let last: DOMRect | null = null;
    let frameId = 0;
    const follow = () => {
      const r = spot.getBoundingClientRect();
      if (!last || r.x !== last.x || r.y !== last.y || r.width !== last.width || r.height !== last.height) {
        last = r;
        spotRect = r;
      }
      frameId = requestAnimationFrame(follow);
    };
    follow();
    return () => cancelAnimationFrame(frameId);
  });

  const where = $derived(full ? 'full' : spotRect ? (faceDock.spotKind ?? 'float') : 'float');
  // The bar shows wherever the face has buttons, except full screen, where the head has the whole screen.
  const barred = $derived(where === 'float' || where === 'window' || where === 'page');
  const box = $derived(placeFloat(faceDock.float, winW, winH));
  const style = $derived(
    where === 'full'
      ? ''
      : spotRect
        ? `left:${spotRect.left}px;top:${spotRect.top}px;width:${spotRect.width}px;height:${spotRect.height}px`
        : `left:${box.x}px;top:${box.y}px;width:${box.w}px;height:${box.h}px`
  );
  const frameClass = $derived(
    {
      full: 'inset-0 z-50 h-dvh w-screen',
      float: cn(
        'z-[45] rounded-xl touch-none cursor-grab active:cursor-grabbing',
        !faceDock.seeThrough && 'border shadow-2xl shadow-black/40'
      ),
      // Over the chat window (z-40), under the dialogs (z-50).
      window: cn('z-[41]', !faceDock.seeThrough && 'border-b'),
      // Under the chat window, which may float over the chat page.
      page: cn('z-30 rounded-xl', !faceDock.seeThrough && 'border shadow-sm'),
      // A live icon in the top bar: the bar's button under it takes the click.
      small: 'z-[45] rounded-md pointer-events-none'
    }[where]
  );

  // Built again when the renderer picked on Settings changes: one can't take over the other's canvas.
  $effect(() => {
    const el = host;
    const asked = faceDock.renderer;
    if (!el) return;
    let alive = true;
    let mounted: Face | null = null;
    failed = false;
    mountFace(el, { bodyUrl: BODY_URL, renderer: asked })
      .then((f) => {
        mounted = f;
        if (!alive) return f.dispose();
        f.setBackground(faceDock.background);
        f.setSeeThrough(faceDock.seeThrough);
        face = f;
      })
      .catch((e: unknown) => {
        console.error('Hiro face did not load', e);
        failed = true;
      });
    return () => {
      alive = false;
      mounted?.dispose();
      face = null;
    };
  });

  onMount(() => {
    // The scrollbar comes and goes with the page's length, not only with the window's size.
    const page = new ResizeObserver(measure);
    page.observe(document.documentElement);
    measure();
    const onFullscreen = () => {
      if (!document.fullscreenElement) full = false;
    };
    document.addEventListener('fullscreenchange', onFullscreen);
    return () => {
      page.disconnect();
      document.removeEventListener('fullscreenchange', onFullscreen);
    };
  });

  $effect(() => {
    face?.setDoing(driver.doing);
  });

  // The dev admin's test strip tunes how much glow stays at rest; elsewhere the face keeps its own values.
  let faceTest = $state<typeof import('./face-test.svelte').faceTest | null>(null);
  if (import.meta.env.DEV) void import('./face-test.svelte').then((m) => (faceTest = m.faceTest));
  $effect(() => {
    if (faceTest) face?.setRestGlow(faceTest.restScreen / 100, faceTest.restEars / 100);
  });

  // The strip says what Hiro is doing, and rolls to the next words when that changes.
  $effect(() => {
    face?.setStripText(stripText(driver.doing));
  });

  $effect(() => {
    face?.setFrame(barred ? BAR : 0, where === 'small' ? 1 : faceDock.zoom, subtitleRoom);
  });

  $effect(() => {
    face?.setBackground(faceDock.background);
  });

  $effect(() => {
    face?.setSeeThrough(faceDock.seeThrough);
  });

  const frameW = $derived(where === 'full' ? winW : (spotRect?.width ?? box.w));
  const frameH = $derived(where === 'full' ? winH : (spotRect?.height ?? box.h));
  // A narrow face (a phone) gets smaller buttons, so all of them fit on its bar.
  const narrow = $derived(frameW < 220);

  // The subtitles' room under the head (the head is drawn above it), their size, and how many letters one
  // holds: two lines at that size.
  const subtitleRoom = $derived(where === 'small' ? 0 : Math.round(Math.min(120, Math.max(34, frameH * 0.2))));
  const subtitlePx = $derived(Math.round(Math.min(30, Math.max(11, frameW * 0.05), subtitleRoom / 2.7)));
  const subtitleChars = $derived(Math.min(90, Math.floor((2 * (frameW - 16)) / (subtitlePx * 0.55))));

  // The mouse anywhere on the page, from the face's centre, in face widths: the face decides when it looks.
  function onPointerMove(e: PointerEvent) {
    if (!face || !host) return;
    const r = host.getBoundingClientRect();
    if (r.width < 1) return;
    face.look((e.clientX - (r.left + r.width / 2)) / r.width, (e.clientY - (r.top + r.height / 2)) / r.width);
  }

  function onPointerOut(e: PointerEvent) {
    if (!e.relatedTarget) face?.look(null, null);
  }

  // Dragging the face moves it, and it reacts to the trip; dragging its corner resizes it, growing up and to the left.
  let drag: { kind: 'move' | 'size'; px: number; py: number; x: number; y: number; w: number } | null = null;

  function startDrag(kind: 'move' | 'size', e: PointerEvent) {
    if (where !== 'float' || e.button !== 0) return;
    if (kind === 'move' && (e.target as HTMLElement).closest('button')) return;
    drag = { kind, px: e.clientX, py: e.clientY, x: box.x, y: box.y, w: box.w };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    e.preventDefault();
    e.stopPropagation();
    if (kind === 'move') face?.dragStart(box.x, box.y);
  }

  function onDrag(e: PointerEvent) {
    if (!drag) return;
    const dx = e.clientX - drag.px;
    const dy = e.clientY - drag.py;
    if (drag.kind === 'move') {
      // Where it is, not the mouse's own jumps: the face works out its speed from that, frame by frame.
      faceDock.moveTo({ x: drag.x + dx, y: drag.y + dy, w: drag.w });
      face?.dragMove(box.x, box.y);
      return;
    }
    // The larger of the two pulls, so a diagonal drag feels even; it grows up and to the left.
    const w = placeFloat({ x: 0, y: 0, w: Math.max(drag.w - dx, drag.w - dy / FACE_RATIO) }, winW, winH).w;
    faceDock.moveTo({ x: drag.x + drag.w - w, y: drag.y + (drag.w - w) * FACE_RATIO, w });
  }

  function endDrag() {
    if (!drag) return;
    if (drag.kind === 'move') face?.dragEnd();
    drag = null;
    faceDock.keep();
  }

  // The mouse wheel over the face makes the head smaller or bigger inside its frame, within its range.
  function wheel(el: HTMLElement) {
    const onWheel = (e: WheelEvent) => {
      if (!barred) return;
      e.preventDefault();
      // As far as the wheel turned (a notch is about 100), so a fast spin and a touchpad both feel even.
      faceDock.zoomBy(Math.exp(-Math.max(-300, Math.min(300, e.deltaY)) * 0.0008));
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }

  // Docking with no chat on screen opens the chat window, and the face docks into it.
  function dock() {
    faceDock.dock();
    if (!faceDock.canDock) chatOverlay.setMode(chatOverlay.mode);
  }

  function maximise() {
    full = true;
    // The browser's own full screen where it has one (not an iPhone); the face covers the window either way.
    frame?.requestFullscreen?.().catch(() => {});
  }

  function restore() {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
    full = false;
  }

  function onKey(e: KeyboardEvent) {
    if (full && e.key === 'Escape') restore();
  }

  const iconButton = $derived(cn('text-white/70 hover:bg-white/10 hover:text-white', narrow ? 'size-5' : 'size-7'));
  const playButton = $derived(
    cn('rounded-full bg-black/45 text-white/80 backdrop-blur-sm hover:bg-black/65 hover:text-white', where === 'full' ? 'size-9' : 'size-7')
  );
</script>

<svelte:window
  onresize={measure}
  onkeydown={onKey}
  onpointermove={onPointerMove}
  onpointerout={onPointerOut}
  onclick={() => face?.blink()}
  ondblclick={() => face?.blink(true)}
/>

<div
  bind:this={frame}
  {@attach wheel}
  class={cn('group fixed overflow-hidden', !faceDock.seeThrough && 'bg-black', frameClass)}
  {style}
  role="region"
  aria-label="Hiro's face"
  onpointerdown={(e) => startDrag('move', e)}
  onpointermove={onDrag}
  onpointerup={endDrag}
  onpointercancel={endDrag}
>
  <div bind:this={host} class="absolute inset-0"></div>
  {#if failed && photoSrc}
    <img src={photoSrc} alt="" class="absolute inset-0 size-full object-cover" />
  {/if}

  {#if where !== 'small'}
    <!-- The reply's words, as a film's subtitles: white with a dark edge, so they read over any background and
         over the page when the face is seen through. -->
    <div
      class="pointer-events-none absolute inset-x-0 bottom-0 flex items-center justify-center px-2 text-center"
      style="height:{subtitleRoom}px"
    >
      {#key driver.words.subtitle?.n}
        {#if driver.words.subtitle}
          <!-- Each word lights as it is said (an estimate from its syllables, or the voice's length): the words still to
               come are dimmer, the one being said is amber. dir="auto" keeps Arabic right to left. -->
          <p
            in:fade={{ duration: 160 }}
            dir="auto"
            class="line-clamp-2 leading-tight font-semibold text-white [text-shadow:0_0_2px_#000,0_0_4px_#000,0_1px_3px_#000]"
            style="font-size:{subtitlePx}px"
          >
            {#each driver.words.subtitle.words as w, i (i)}
              <span
                class={cn(
                  'transition-colors duration-100',
                  i === driver.words.word ? 'text-amber-300' : i > driver.words.word && 'text-white/55'
                )}>{w.text}</span
              >{' '}
            {/each}
          </p>
        {/if}
      {/key}
    </div>
    {#if driver.saying}
      <!-- Always there while something is said, with no mouse over the face: a phone has none -->
      <div class="absolute top-10 right-1.5 flex gap-1" role="group" aria-label="What Hiro is saying">
        {#if voicePlayer.current?.hiro}
          <Button
            variant="ghost"
            size="icon"
            class={playButton}
            title={voicePlayer.playing ? 'Pause' : 'Play'}
            aria-label={voicePlayer.playing ? 'Pause' : 'Play'}
            onclick={() => (voicePlayer.playing ? voicePlayer.pause() : voicePlayer.resume())}
          >
            {#if voicePlayer.playing}<Pause size={14} fill="currentColor" />{:else}<Play size={14} fill="currentColor" />{/if}
          </Button>
        {/if}
        <Button variant="ghost" size="icon" class={playButton} title="Stop" aria-label="Stop" onclick={() => driver.stop()}>
          <Square size={12} fill="currentColor" />
        </Button>
      </div>
    {/if}
    <!-- The buttons, on a see-through bar over the top of the face; the head is drawn below it. The bar shows only
         while the mouse is over the face (or a key moves to one of its buttons), and hides again the moment the mouse
         leaves, even after a click. -->
    <div
      class={cn(
        'absolute inset-x-0 top-0 flex h-9 items-center gap-0.5 px-1 transition-opacity',
        barred && 'bg-black/45 backdrop-blur-sm',
        barred && 'opacity-0 group-hover:opacity-100 has-[:focus-visible]:opacity-100'
      )}
    >
      {#if where === 'float'}
        <!-- The resize corner, at the top left: the face grows up and to the left, away from where it starts. -->
        <Button
          variant="ghost"
          size="icon"
          class={cn(iconButton, 'cursor-nwse-resize')}
          title="Resize"
          aria-label="Resize Hiro's face"
          onpointerdown={(e: PointerEvent) => startDrag('size', e)}
        >
          <MoveDiagonal2 size={14} />
        </Button>
      {/if}
      {#if where !== 'full'}
        <Button variant="ghost" size="icon" class={iconButton} title="Next background" aria-label="Next background" onclick={() => faceDock.nextBackground()}>
          <Wallpaper size={14} />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          class={cn(iconButton, faceDock.seeThrough && 'bg-white/15 text-white')}
          title="See-through"
          aria-label="See-through"
          aria-pressed={faceDock.seeThrough}
          onclick={() => faceDock.toggleSeeThrough()}
        >
          <SquareDashed size={14} />
        </Button>
      {/if}
      <div class="ml-auto flex gap-0.5">
        {#if where === 'full'}
          <Button variant="ghost" size="icon" class="size-9 text-white/70 hover:bg-white/10 hover:text-white" title="Back" aria-label="Back" onclick={restore}>
            <Minimize2 size={18} />
          </Button>
        {:else}
          {#if where === 'float'}
            {#if faceDock.float}
              <Button variant="ghost" size="icon" class={iconButton} title="Default size and place" aria-label="Default size and place" onclick={() => faceDock.reset()}>
                <RotateCcw size={14} />
              </Button>
            {/if}
            <Button variant="ghost" size="icon" class={iconButton} title="Dock in the chat" aria-label="Dock in the chat" onclick={dock}>
              <PanelTop size={15} />
            </Button>
          {:else}
            <Button variant="ghost" size="icon" class={iconButton} title="Float" aria-label="Float" onclick={() => faceDock.undock()}>
              <PictureInPicture2 size={15} />
            </Button>
          {/if}
          <Button variant="ghost" size="icon" class={iconButton} title="Full screen" aria-label="Full screen" onclick={maximise}>
            <Maximize2 size={15} />
          </Button>
          <Button variant="ghost" size="icon" class={iconButton} title="Make small" aria-label="Make small" onclick={() => faceDock.makeSmall()}>
            <Minus size={15} />
          </Button>
        {/if}
      </div>
    </div>
  {/if}
</div>
