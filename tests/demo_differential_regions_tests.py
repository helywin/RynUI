"""Analytic ROI/raster controls; no browser/native or environment calibration claim."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from demo_differential.regions import (geometry, union, physical_box, crop_rgba, raster_metrics, contour_distance,
                                       coverage_metrics,reference_aa_is_bounded,capture_aperture,vertical_capture_slices,
                                       paired_text_groups,text_groups)
from demo_differential.protocol import ProtocolError


def rectangle(x=0, y=0, width=10, height=10):
    return dict(x=x, y=y, width=width, height=height)


def pixels(width, height, points):
    return b''.join(bytes((0, 0, 0, 255) if (x, y) in points else (255, 255, 255, 255))
                    for y in range(height) for x in range(width))


class RegionTests(unittest.TestCase):
    def test_equal_coverage_uses_the_same_contour_and_presence_contract(self):
        for sample,contrast,thin,contour in ((0,False,False,None),(.249,False,True,None),
                                             (.25,False,True,0),(.4985,True,False,None),
                                             (127/255,True,False,0),(.5,False,False,0)):
            with self.subTest(sample=sample,contrast=contrast,thin=thin):
                # Mixed sequence types take the general contour calculation.
                plane = [0,sample,0,sample]
                kwargs = dict(full_contrast_rgb8=contrast,thin_ink=thin)
                same = coverage_metrics(plane,plane.copy(),(2,2),**kwargs)
                self.assertEqual(same,coverage_metrics(plane,tuple(plane),(2,2),**kwargs))
                self.assertEqual(same['contour_distance_px'],contour)
                self.assertEqual(same['required_ink_present'],sample>0)
        with self.assertRaises(ProtocolError):
            coverage_metrics([1.01],[1.01],(1,1))

    def test_culled_native_run_preserves_measured_groups_without_fabricating_ink(self):
        group = dict(byte_begin=0, byte_end=3, advance=14, line=0, boxes=[])
        text = dict(content='眀', bounds=rectangle(y=30), content_clip=rectangle(height=30),
                    semantic_groups=[group], ink_instances=[])
        self.assertEqual(text_groups(text, 'native', allow_native_cull=True), [dict(group, content='眀')])
        for invalid in (dict(text, content_clip=rectangle(height=31)),
                        dict(text, content_clip=rectangle(height=-1)),
                        dict(text, content_clip=None),
                        dict(text, ink_instances=[{'byte_begin': 10, 'byte_end': 13}])):
            with self.assertRaises(ProtocolError):
                text_groups(invalid, 'native', allow_native_cull=True)
        with self.assertRaises(ProtocolError):
            text_groups(text, 'native')

    def test_text_pairing_preserves_the_smallest_shared_spans_and_observed_ranges(self):
        def group(begin, end, x, width):
            return dict(byte_begin=begin, byte_end=end, line=0, advance=width, boxes=[rectangle(x=x, width=width)])

        web_groups = [group(0, 3, 25, 12), group(3, 4, 10, 7.25), group(4, 5, 17.234375, 7.25)]
        native_groups = [group(3, 5, 10, 14.484375), group(0, 3, 25, 12)]
        web = dict(content='中fi', semantic_groups=web_groups)
        native = dict(content=web['content'], semantic_groups=native_groups,
                      ink_instances=[dict(byte_begin=item['byte_begin'], byte_end=item['byte_end'], line=0,
                                          rotation_degrees=0, color=[], clip=[], translation=[])
                                     for item in native_groups])
        paired = list(paired_text_groups(web, native))
        self.assertEqual([(a['content'], b['content']) for a, b in paired], [('中', '中'), ('fi', 'fi')])
        self.assertEqual(paired[1][0]['advance'], paired[1][1]['advance'])
        self.assertEqual(paired[1][0]['boxes'], web_groups[1]['boxes'] + web_groups[2]['boxes'])
        with self.assertRaisesRegex(ProtocolError, 'completely cover'):
            list(paired_text_groups(dict(web, semantic_groups=web_groups[1:]), native))
        web_groups[-1]['line'] = 1
        with self.assertRaisesRegex(ProtocolError, 'observed line boundary'):
            list(paired_text_groups(web, native))

    def test_vertical_tiles_use_actual_clips_and_guard_overlap(self):
        size=(1920,1350)
        required=(-2,-2,1010,2690)
        frames=[]
        for web_y,native_y in ((16,96),(-600,-516),(-908,-1022)):
            apertures=(capture_aperture(rectangle(16,web_y),rectangle(0,0,1280,900),size,1.5),
                       capture_aperture(rectangle(344,native_y),rectangle(288,76,784,808),size,1.5))
            frames.append(apertures)
        slices=vertical_capture_slices(required,frames,2)
        self.assertEqual(slices[0][1][1],required[1])
        self.assertEqual(slices[-1][1][3],required[3])
        for left,right in zip(slices,slices[1:]):
            self.assertEqual(left[1][3],right[1][1])
        for bad in (frames[:1]+frames[2:],frames[:-1],frames[::-1],
                    [(frames[0][0],(-1,*frames[0][1][1:])),*frames[1:]]):
            with self.assertRaises(ProtocolError):
                vertical_capture_slices(required,bad,2)
        with self.assertRaises(ProtocolError):
            capture_aperture(rectangle(16.25,0),rectangle(0,0,1280,900),size,1.5)

    def test_reference_aa_band_cannot_expand_with_native_residual(self):
        self.assertTrue(reference_aa_is_bounded([0,.25,1,1,.25,0],(6,1)))
        self.assertFalse(reference_aa_is_bounded([.1,.25,.4,1,1,.4,.25,.1],(8,1)))
        def square(ink):
            return [ink if 1<=x<=7 and 1<=y<=7 else 0 for y in range(9) for x in range(9)]
        self.assertTrue(reference_aa_is_bounded(square(.994),(9,9),uncertainty=.008))
        self.assertFalse(reference_aa_is_bounded(square(.99),(9,9),uncertainty=.008))
        bounds=[.008]*81
        self.assertTrue(reference_aa_is_bounded(square(.994),(9,9),uncertainty=bounds))
        bounds[40]=.004
        self.assertFalse(reference_aa_is_bounded(square(.994),(9,9),uncertainty=bounds))
        with self.assertRaises(ProtocolError):
            reference_aa_is_bounded([.5],(1,1),uncertainty=.5)
        with self.assertRaises(ProtocolError):
            reference_aa_is_bounded(square(.994),(9,9),uncertainty=bounds[:-1])

    def test_subpixel_contour_distinguishes_a_code_crossing_from_a_pixel_shift(self):
        reference=[0,.49,1,1,0]
        nearby=[0,.51,1,1,0]
        moved=[0,0,.49,1,1]
        self.assertLess(coverage_metrics(reference,nearby,(5,1))['contour_distance_px'],.1)
        self.assertGreaterEqual(coverage_metrics(reference,moved,(5,1))['contour_distance_px'],1)
        self.assertIsNone(coverage_metrics(reference,[0]*5,(5,1))['contour_distance_px'])

    def test_opaque_rgb8_midpoint_codes_keep_the_same_frame_contour(self):
        reference=[0,128/255,128/255,0]
        native=[0,127/255,127/255,0]
        self.assertIsNone(coverage_metrics(reference,native,(4,1))['contour_distance_px'])
        result=coverage_metrics(reference,native,(4,1),full_contrast_rgb8=True)
        self.assertEqual(result['contour_distance_px'],0)
        self.assertGreater(result['coverage_mass_relative_error'],0)
        shifted=[0,0,127/255,127/255]
        distance=coverage_metrics(reference,shifted,(4,1),full_contrast_rgb8=True)['contour_distance_px']
        self.assertGreaterEqual(distance,1)
        self.assertLessEqual(distance,1+1/32)
        missing=[0,126/255,126/255,0]
        self.assertIsNone(coverage_metrics(reference,missing,(4,1),full_contrast_rgb8=True)['contour_distance_px'])

    def test_thin_ink_keeps_subpixel_contour_and_requires_matching_presence(self):
        reference = [0, .3, .46, .33, 0, 0]
        dims = (len(reference), 1)
        self.assertIsNone(coverage_metrics(reference, reference, dims)['contour_distance_px'])
        self.assertEqual(coverage_metrics(reference, reference, dims, thin_ink=True)['contour_distance_px'], 0)
        moved = [0] + reference[:-1]
        self.assertGreaterEqual(coverage_metrics(reference, moved, dims, thin_ink=True)['contour_distance_px'], 1)
        for invalid in ([0]*6, [value/2 for value in reference], [0, .3, .55, .33, 0, 0]):
            self.assertIsNone(coverage_metrics(reference, invalid, dims, thin_ink=True)['contour_distance_px'])
        self.assertFalse(reference_aa_is_bounded(reference, dims))
        self.assertTrue(reference_aa_is_bounded(reference, dims, thin_ink=True))
        self.assertFalse(reference_aa_is_bounded([0,.02,0,.33,0,0], dims, thin_ink=True))

    def test_local_coverage_and_projection_catch_last_glyph_pixel(self):
        reference=[1.]*100
        native=reference[:]
        native[-1]=0
        result=coverage_metrics(reference,native,(10,10))
        self.assertLess(result['coverage_mass_relative_error'],.05)
        self.assertGreater(result['coverage_local_relative_error'],.05)
        self.assertGreater(result['projection_relative_error'],.05)
        self.assertGreater(result['contour_distance_px'],.5)
        blank=coverage_metrics([0]*4,[0]*4,(2,2))
        self.assertFalse(blank['required_ink_present'])
        self.assertIsNone(blank['contour_distance_px'])

    def test_local_error_uses_reference_ink_even_when_window_is_nearly_empty(self):
        reference = [1, 1, 0, 0] * 2 + [0] * 8
        native = reference[:]
        native[-1] = 1/255
        result = coverage_metrics(reference, native, (4, 4))
        self.assertAlmostEqual(result['coverage_local_relative_error'], 1/(4*255))
        self.assertAlmostEqual(result['projection_relative_error'], 1/(2*255))
        self.assertEqual(result['contour_distance_px'], 0)

    def test_only_declared_sample_origin_can_translate(self):
        a, b = rectangle(12, 24), rectangle(112, 224)
        self.assertEqual(geometry(a, b, rectangle(10, 20), rectangle(110, 220)), dict(x=0, y=0, width=0, height=0))
        b['x'] += 1
        self.assertEqual(geometry(a, b, rectangle(10, 20), rectangle(110, 220))['x'], 1)
        b['width'] -= 1
        self.assertEqual(union(a, rectangle(13, 24, 8, 10)), a)

    def test_fractional_dpr_floor_ceil_and_guard(self):
        for dpr in (1, 1.25, 1.5, 2):
            box = physical_box(rectangle(.25, .5, 1, 2), dpr)
            self.assertLessEqual(box[0], .25 * dpr - 2)
            self.assertGreaterEqual(box[2], 1.25 * dpr + 2)
        for dpr in (0, True, float('nan')):
            with self.assertRaises(ProtocolError):
                physical_box(rectangle(), dpr)
        with self.assertRaises(ProtocolError):
            physical_box(rectangle(), 1, guard=1)

    def test_no_empty_roi_silent_clip_or_resize(self):
        data = pixels(4, 4, {(1, 1)})
        self.assertEqual(len(crop_rgba(data, (4, 4), (1, 1, 3, 3))), 16)
        for box in ((0, 0, 0, 1), (-1, 0, 3, 4), (0, 0, 5, 4)):
            with self.subTest(box=box), self.assertRaises(ProtocolError):
                crop_rgba(data, (4, 4), box)
        with self.assertRaises(ProtocolError):
            union(rectangle(width=0), rectangle())
        with self.assertRaises(ProtocolError):
            raster_metrics(data, data, (5, 4), (255, 255, 255, 255))

    def test_small_missing_icon_cannot_be_diluted_by_large_background(self):
        icon = {(10, 10), (10, 11), (11, 10), (11, 11)}
        ref, missing = pixels(400, 300, icon), pixels(400, 300, set())
        result = raster_metrics(ref, missing, (400, 300), (255, 255, 255, 255))
        self.assertEqual(result['changed_pixels'], 4)
        self.assertEqual(result['changed_components'], [4])
        self.assertEqual(result['max_channel_residual'], 255)
        self.assertFalse(result['required_ink_present'])
        self.assertIsNone(result['contour_distance_px'])

    def test_double_blank_cropped_character_and_one_pixel_shift_are_red_metrics(self):
        ink = {(x, y) for x in range(2, 5) for y in range(2, 6)}
        ref = pixels(10, 10, ink)
        for actual in (set(), {(x + 1, y) for x, y in ink}, {(x, y) for x, y in ink if x != 4}):
            metrics = raster_metrics(ref, pixels(10, 10, actual), (10, 10), (255, 255, 255, 255))
            self.assertGreater(metrics['max_channel_residual'], 0)
        blank = pixels(10, 10, set())
        self.assertFalse(raster_metrics(blank, blank, (10, 10), (255, 255, 255, 255))['required_ink_present'])
        correct = raster_metrics(ref, ref, (10, 10), (255, 255, 255, 255))
        self.assertTrue(correct['required_ink_present'])
        self.assertEqual(correct['contour_distance_px'], 0)
        self.assertEqual(correct['coverage_mass_relative_error'], 0)
        self.assertEqual(contour_distance({(0, 0)}, {(1, 1)}), 2 ** .5)
        self.assertIsNone(contour_distance({(0, 0)}, {(3, 0)}))


if __name__ == '__main__':
    unittest.main()
