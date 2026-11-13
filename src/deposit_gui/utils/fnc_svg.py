from PySide6 import (QtWidgets, QtCore, QtGui, QtSvg)
from svgelements import (
	SVG, Group, Image, Path, Polygon, Polyline, Line
)
import base64
import binascii
import math
import re
from xml.etree import ElementTree

_IMAGE_DATA_URI_FORMATS = {
	"image/jpeg": "JPG",
	"image/jpg": "JPG",
	"image/png": "PNG",
}

def _image_from_data_uri(data):

	header, separator, encoded = data.partition(",")
	header_lower = header.lower()
	if separator != ",":
		raise ValueError("Malformed embedded image data URI: missing comma")
	if not header_lower.startswith("data:image/"):
		raise ValueError("Unsupported embedded image data URI")
	if not header_lower.endswith(";base64"):
		raise ValueError("Unsupported embedded image data URI encoding")

	mime_type = header[len("data:"):-len(";base64")].lower()
	if mime_type not in _IMAGE_DATA_URI_FORMATS:
		raise ValueError(
			"Unsupported embedded image MIME type: %s" % (mime_type)
		)

	try:
		image_data = base64.b64decode(encoded, validate = True)
	except (binascii.Error, ValueError) as error:
		raise ValueError(
			"Invalid base64 payload for embedded %s image" % (mime_type)
		) from error

	image = QtGui.QImage()
	if not image.loadFromData(image_data, _IMAGE_DATA_URI_FORMATS[mime_type]):
		raise ValueError("Could not load embedded %s image" % (mime_type))
	return image

def svg_element_to_coords(element, scale = 1):
	
	coords = []
	if isinstance(element, Path):
		for segment in element:
			if isinstance(segment, Line):
				if not coords:
					coords.append([
						segment.start.x * scale,
						segment.start.y * scale,
					])
				coords.append([
					segment.end.x * scale, 
					segment.end.y * scale,
				])
		if coords:
			if coords[-1] == coords[0]:
				coords = coords[:-1]
	
	elif isinstance(element, Polygon):
		coords = [[point.x * scale, point.y * scale] for \
			point in element.points]
	
	elif isinstance(element, Polyline):
		coords = [[point.x * scale, point.y * scale] for \
			point in element.points]
	
	return coords

def svg_to_raster(path_svg, path_raster, 
	scale = 1,
	dpi = 72,
	width = None,
	height = None,
	max_side = None,
	stroke_width = None,
):
	
	def _coords_to_path(coords):
		
		path = QtGui.QPainterPath()
		path.moveTo(coords[0][0], coords[0][1])
		for point in coords[1:]:
			path.lineTo(point[0], point[1])
		return path	
		
	with open(path_svg, "r", encoding="utf-8") as f:
		src_svg = f.read()
	
	renderer = QtSvg.QSvgRenderer()
	if not renderer.load(QtCore.QXmlStreamReader(src_svg)):
		raise ValueError("Could not render SVG: %s" % (path_svg))
	size = renderer.defaultSize()
	if size.width() <= 0 or size.height() <= 0:
		size = renderer.viewBoxF().size()
	if any(not math.isfinite(value) or value <= 0 for value in
		(size.width(), size.height())):
		root = ElementTree.fromstring(src_svg)
		metadata_tags = {"{http://www.w3.org/2000/svg}" + tag for tag in
			("desc", "title", "metadata")}
		if size.width() == 0 and size.height() == 0 and all(
			child.tag in metadata_tags for child in root
		):
			return False
		raise ValueError("SVG has no positive, finite dimensions: %s" % (path_svg))

	collect = {}  # {lap_id: [i, j, coords, transform, x0, y0], ...}
	
	for m_img in re.finditer("<image (.*?)/>", src_svg):
		i_img, j_img = m_img.start(0), m_img.end(0)
		lap_id = None
		for m_id in re.finditer(''' id="(.*?)"''', src_svg[i_img:j_img]):
			i_id, j_id = m_id.start(0) + 5, m_id.end(0) - 1
			lap_id = src_svg[i_img + i_id : i_img + j_id]
			break
		if lap_id is None:
			continue
		for m_data in re.finditer(''' xlink:href="(.*?)"''', src_svg[i_img:j_img]):
			collect[lap_id] = [
				i_img + m_data.start(0) + 13,
				i_img + m_data.end(0) - 1,
				None,
				None,
				None,
				None,
			]
	
	svg = SVG.parse(path_svg)
	for element in svg.elements():
		if isinstance(element, SVG):
			continue
		
		if isinstance(element, Group):
			if element.id not in collect:
				continue
			clip_path = [el for el in element.clip_path if \
				(el.__class__ in [Path, Polygon, Polyline])]
			if clip_path:
				collect[element.id][2] = svg_element_to_coords(clip_path[0], 1)
		
		elif isinstance(element, Image):
			if element.id not in collect:
				continue
			transform = element.transform
			x0, y0 = element.x, element.y
			collect[element.id][3:] = [transform, x0, y0]
	
	idxs = []
	for lap_id in collect:
		if len(collect[lap_id]) != 6:
			continue
		idxs.append(collect[lap_id])
	idxs = sorted(idxs, key = lambda row: row[:2])[::-1]
	
	for i, j, coords, transform, x0, y0 in idxs:

		data = src_svg[i:j]

		if not data.lower().startswith("data:image/"):
			continue

		image = _image_from_data_uri(data)
		
		transform = QtGui.QTransform(
			transform.a,
			transform.b,
			transform.c,
			transform.d,
			transform.e,
			transform.f,
		)
		
		pixmap = QtGui.QPixmap(image)
		
		collect = []
		for x, y in coords:
			point = transform.inverted()[0].map(QtCore.QPointF(x, y))
			collect.append([point.x() - x0, point.y() - y0])
		coords = collect
		
		w = pixmap.width()
		h = pixmap.height()
		path = _coords_to_path(coords)
		outline_path = QtWidgets.QGraphicsPathItem(path)
		outline_path.setBrush(QtCore.Qt.GlobalColor.white)
		mask = QtGui.QPixmap(w, h)
		mask.fill(QtCore.Qt.GlobalColor.black)
		painter = QtGui.QPainter(mask)
		outline_path.paint(painter, QtWidgets.QStyleOptionGraphicsItem())
		painter.end()
		mask = mask.createMaskFromColor(QtCore.Qt.GlobalColor.white, QtCore.Qt.MaskMode.MaskOutColor)
		pixmap.setMask(mask)
		image = pixmap.toImage()
		ba = QtCore.QByteArray()
		buffer = QtCore.QBuffer(ba)
		buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
		image.save(buffer, "PNG")
		data = "data:image/png;base64," + ba.toBase64().data().decode("ascii")
		
		src_svg = src_svg[:i] + data + src_svg[j:]
	
	if stroke_width is not None:
		stroke_width = str(stroke_width)
		collect = ""
		j_last = 0
		for m in re.finditer(''' stroke-width="(.*?)"''', src_svg):
			i, j = m.start(0) + 15, m.end(0)
			collect += src_svg[j_last:i] + stroke_width + "\""
			j_last = j
		if j_last < len(src_svg):
			collect += src_svg[j_last:]
		src_svg = collect
	
	if not renderer.load(QtCore.QXmlStreamReader(src_svg)):
		raise ValueError("Could not render processed SVG: %s" % (path_svg))
	
	res_mul = dpi / 25.4 # to dots/mm
	
	if (width is None) and (height is None) and (max_side is None):
		w = size.width() * scale * res_mul * 50/177
		h = size.height() * scale * res_mul * 50/177
	else:
		w, h = size.width(), size.height()
		
		if max_side is not None:
			width, height = None, None
			if w > h:
				width = max_side
			else:
				height = max_side
		
		if (width is not None) and (height is not None):
			w, h = width, height
		elif width is not None:
			h = width * (h / w)
			w = width
		else:
			w = height * (w / h)
			h = height
	
	if any(not math.isfinite(value) or value <= 0 for value in (w, h)):
		raise ValueError("Raster dimensions must be positive and finite: %s" % (path_svg))
	image = QtGui.QImage(QtCore.QSize(max(1, int(w)), max(1, int(h))), QtGui.QImage.Format.Format_RGB32)
	image.setDotsPerMeterX(dpi * 39.37)
	image.setDotsPerMeterY(dpi * 39.37)
	image.fill(QtGui.QColor(QtCore.Qt.GlobalColor.white).rgb())
	painter = QtGui.QPainter(image)
	renderer.render(painter)
	painter.end()
	if not image.save(path_raster):
		raise OSError("Could not save SVG raster image: %s" % (path_raster))
	return True

