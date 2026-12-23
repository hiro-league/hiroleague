// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): copied from the proof (now DesignHiro's brand pages), typed when the face becomes its package.
import * as THREE from 'three';

// A dark photo studio for reflections: a near-black room with a few soft boxes, like a product shot.
// The glossy parts show the boxes as clean highlights and keep their own colour elsewhere. Nothing bright sits
// straight behind the camera, so the screen's glass shows no hot spot in its middle.
// Each renderer turns the room into reflections with its own PMREMGenerator.
export function studioRoom() {
  const room = new THREE.Scene();
  const walls = new THREE.Mesh(
    new THREE.BoxGeometry(40, 40, 40),
    new THREE.MeshBasicMaterial({ color: 0x050506, side: THREE.BackSide }),
  );
  room.add(walls);

  const box = (w, h, intensity, position, lookAt, colour = 0xffffff) => {
    const m = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(colour).multiplyScalar(intensity), side: THREE.DoubleSide }),
    );
    m.position.set(...position);
    m.lookAt(...lookAt);
    room.add(m);
  };
  // A big soft box above and in front: the long highlight along the top of every rounded edge.
  box(22, 6, 3.2, [0, 16, 8], [0, 0, 0]);
  // Two tall strips on the sides, a little behind: rim light on the sides of the segments and headphones.
  box(4, 20, 2.4, [-17, 2, -3], [0, 0, 0]);
  box(4, 20, 2.0, [17, 2, -3], [0, 0, 0]);
  // A low, dim fill from the front left, off the camera's axis.
  box(10, 3, 0.9, [-11, -6, 14], [0, 0, 0], 0xfff2e0);

  return room;
}
