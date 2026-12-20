"""CPU-only spatialmap checks. Synthetic images exist only in memory."""
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
if Path(__file__).parent.name == 'tests':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spatialmap
import cv2
import numpy as np


def jpeg(image, quality=88):
    ok, data = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    assert ok
    return data.tobytes()


def text(img, value, xy, size, color, thickness=1):
    cv2.putText(img, value, xy, cv2.FONT_HERSHEY_SIMPLEX, size, color, thickness, cv2.LINE_AA)


def label(img, value, x, y, scale, color):
    # Short labels drawn as strokes so the test needs no fonts or network.
    glyphs = {
        '山': [[(1, 3), (1, 9), (9, 9), (9, 3)], [(5, 0), (5, 9)]],
        '水': [[(5, 0), (5, 10), (3, 9)], [(0, 3), (3, 3), (2, 6), (0, 8)],
              [(9, 2), (6, 5)], [(5, 2), (7, 6), (10, 9)]],
        '日': [[(2, 1), (8, 1), (8, 9), (2, 9), (2, 1)], [(2, 5), (8, 5)]],
        '月': [[(0, 10), (2, 7), (2, 1), (9, 1), (9, 10), (7, 9)],
              [(2, 4), (9, 4)], [(2, 7), (9, 7)]],
    }
    for char in value:
        for path in glyphs[char]:
            pts = np.int32(path) * scale + (x, y)
            cv2.polylines(img, [pts.astype(np.int32)], False, color, max(2, scale - 1), cv2.LINE_AA)
        x += 13 * scale


def window(width, height):
    """A route app with an illustrated map, waypoint labels, list and button."""
    navy, blue, white = (53, 37, 23), (207, 93, 29), (255, 255, 255)
    img = np.full((720, 1080, 3), (248, 245, 241), np.uint8)
    img[:94] = navy
    label(img, '山水', 38, 24, 4, white)
    text(img, 'Trail atlas', (166, 61), 1.05, white, 2)
    text(img, 'ROUTES      SAVED    /    SEARCH', (510, 55), .67, white, 2)
    cv2.circle(img, (1012, 46), 24, (47, 177, 246), -1, cv2.LINE_AA)
    text(img, 'A', (1003, 54), .71, navy, 2)

    # Irregular contour lines and a single path. No tiled texture or QR codes.
    rng = np.random.default_rng(318)
    img[126:545, 36:667] = (219, 235, 208)
    for k in range(13):
        xs = np.arange(45, 665, 23)
        ys = 149 + 29*k + 11*np.sin(xs/(27+k) + k) + rng.uniform(-8, 8, len(xs))
        cv2.polylines(img, [np.int32(np.c_[xs, ys])], False, (147, 190, 148), 2, cv2.LINE_AA)
    cv2.ellipse(img, (200, 227), (122, 53), -21, 0, 360, (224, 164, 88), -1, cv2.LINE_AA)
    text(img, 'Lake', (151, 235), .8, white, 2)
    trail = np.int32([(98, 468), (160, 400), (241, 443), (285, 367), (356, 309),
                      (434, 387), (536, 361), (592, 252), (482, 180)])
    cv2.polylines(img, [trail], False, white, 13, cv2.LINE_AA)
    cv2.polylines(img, [trail], False, blue, 7, cv2.LINE_AA)
    for i, (x, y) in enumerate(trail[::2]):
        x, y = int(x), int(y)
        cv2.circle(img, (x, y), 19, navy, -1, cv2.LINE_AA)
        text(img, str(i + 1), (x - 8, y + 9), .76, white, 2)
    text(img, 'Ridge 405m', (354, 271), .67, navy, 2)
    text(img, 'SOUTH 2.5 km', (371, 503), .62, navy, 2)
    text(img, '06:35  /  +18 C', (707, 166), .87, navy, 2)
    for i, (name, distance) in enumerate([('Pines', '0.3'), ('Overlook', '1.7'), ('Base', '3.1')]):
        y = 196 + i * 116
        color = blue if i == 1 else white
        foreground = white if i == 1 else navy
        cv2.rectangle(img, (696, y), (1042, y + 93), color, -1)
        text(img, name, (725, y + 40), .82, foreground, 2)
        text(img, distance + ' km', (726, y + 73), .62, foreground, 2)
        cv2.line(img, (950, y + 41), (970, y + 62), foreground, 4, cv2.LINE_AA)
        cv2.line(img, (970, y + 62), (1000, y + 26 + i*6), foreground, 4, cv2.LINE_AA)
    img[580:, :] = white
    label(img, '日月', 54, 622, 3, navy)
    text(img, 'JUN 17', (157, 656), .9, navy, 2)
    text(img, '03 h 25 min', (400, 656), .9, navy, 2)
    cv2.rectangle(img, (743, 603), (1027, 684), (73, 111, 25), -1)
    text(img, 'START  >', (792, 657), 1.1, white, 3)
    return cv2.resize(img, (width, height), interpolation=cv2.INTER_AREA)


def backdrop(width, height):
    y = np.linspace(0, 52, height, dtype=np.uint8)[:, None, None]
    img = np.empty((height, width, 3), np.uint8)
    img[:] = y + np.uint8([46, 30, 18])
    text(img, '10:24', (26, 43), .77, (210, 223, 219), 2)
    cv2.circle(img, (width//2, height-30), 13, (255, 184, 20), -1)
    return img


def project(layer, size, corners):
    width, height = size
    h, w = layer.shape[:2]
    matrix = cv2.getPerspectiveTransform(np.float32([(0, 0), (w, 0), (w, h), (0, h)]),
                                         np.float32(corners))
    dst = backdrop(width, height)
    cv2.warpPerspective(layer, matrix, size, dst=dst, borderMode=cv2.BORDER_TRANSPARENT)
    # Reference coordinates for route markers, selected item and footer button.
    points = np.float64([(356, 309), (536, 361), (800, 348), (873, 645)]) / (1080, 720)
    physical = points * (w, h)
    homogeneous = np.c_[physical, np.ones(len(points))] @ matrix.T
    scene = homogeneous[:, :2] / homogeneous[:, 2:] / (width, height)
    return dst, points, [tuple(map(float, p)) for p in scene]


CASES = [
    ('landscape', (1080, 720), (1440, 900),
     [(177, 108), (1240, 111), (1237, 809), (178, 813)], 90),
    ('perspective', (960, 680), (1280, 800),
     [(214, 98), (1034, 156), (1004, 687), (265, 725)], 75),
    ('portrait', (756, 864), (1360, 900),
     [(399, 143), (956, 95), (935, 795), (345, 744)], 81),
]


class Registration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, size, video, corners, _ = CASES[0]
        cls.layer = window(*size)
        cls.source = jpeg(cls.layer)
        cls.video, _, cls.scene = project(cls.layer, video, corners)

    def setUp(self):
        cv2.setRNGSeed(101)

    def test_known_locations(self):
        for name, size, video, corners, quality in CASES:
            with self.subTest(name=name):
                layer = window(*size)
                image, reference, scene = project(layer, video, corners)
                result = spatialmap.locate(jpeg(layer, 93), jpeg(image, quality), scene)
                recovered = np.asarray(result, dtype=float)
                self.assertEqual(recovered.shape, reference.shape)
                errors = np.linalg.norm((recovered - reference) * size, axis=1)
                print('%s, %d points, layer error mean %.2f px, max %.2f px' %
                      (name, len(errors), errors.mean(), errors.max()))
                self.assertTrue(np.all((recovered >= 0) & (recovered <= 1)))
                self.assertLess(float(errors.max()), 8.0)

    def test_background_rejects_whole_gesture(self):
        with self.assertRaises(spatialmap.Unmatched):
            spatialmap.locate(self.source, jpeg(self.video), [self.scene[0], (.96, .48)])

    def test_covered_control(self):
        occluded = self.video.copy()
        h, w = occluded.shape[:2]
        x, y = np.rint(np.asarray(self.scene[2]) * (w, h)).astype(int).tolist()
        cv2.rectangle(occluded, (x-115, y-91), (x+115, y+91), (15, 16, 22), -1)
        with self.assertRaises(spatialmap.Unmatched):
            spatialmap.locate(self.source, jpeg(occluded), [self.scene[2]])

    def test_blank_or_invalid(self):
        empty = jpeg(np.full_like(self.video, 110))
        for name, layer, video in [('blank scene', self.source, empty),
                                   ('blank layer', empty, jpeg(self.video)),
                                   ('invalid JPEG', self.source, b'invalid')]:
            with self.subTest(name=name), self.assertRaises(spatialmap.Unmatched):
                spatialmap.locate(layer, video, [self.scene[0]])

    def test_bad_gesture(self):
        encoded = jpeg(self.video)
        for points in [[], [(-.1, .5)], [(.3, 1.01)], [(float('nan'), .4)]]:
            with self.subTest(points=points), self.assertRaises(spatialmap.Unmatched):
                spatialmap.locate(self.source, encoded, points)

    def test_unrelated_application(self):
        other = backdrop(1440, 900)
        for row in range(8):
            y = 130 + 90 * row
            text(other, 'MIX  %02d' % (row + 1), (125, y), .88, (220, 235, 220), 2)
            for col in range(49):
                x = 315 + 20 * col
                value = int(27 * np.sin(.8 * col + row) + 35)
                cv2.rectangle(other, (x, y-33), (x + 11, y-33+value), (179, 190, 60), -1)
        with self.assertRaises(spatialmap.Unmatched):
            spatialmap.locate(self.source, jpeg(other), [self.scene[0]])

    def test_duplicate_projection(self):
        # Identical copies at different offsets. No selected window identity
        # can be inferred from either copy alone.
        tile = cv2.resize(self.layer, (672, 448), interpolation=cv2.INTER_AREA)
        video = backdrop(1536, 768)
        point = ((48 + 672*356/1080)/1536, (160 + 448*309/720)/768)
        video[160:608, 48:720] = tile
        # Confirm the same location is verifiable with just one copy.
        match, = spatialmap.locate(self.source, jpeg(video), [point])
        self.assertLess(np.linalg.norm(np.asarray(match) * (1080, 720) - (356, 309)), 8.0)
        video[160:608, 816:1488] = tile
        with self.assertRaises(spatialmap.Unmatched):
            spatialmap.locate(self.source, jpeg(video), [point])


if __name__ == '__main__':
    unittest.main()
