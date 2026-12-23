"""Chinese-only public result serialization; original document text is never translated."""
import json

VERSION = '1.0'
KEYS = {
    'formula': '公式',
    'line_number':'原始行号', 'text_encoding':'文本编码',
    'mail_headers':'邮件信息', 'subject':'主题', 'sender':'发件人', 'recipients':'收件人',
    'cc':'抄送', 'mail_date':'邮件日期', 'message_id':'邮件标识', 'attachments':'附件列表',
    'attachment_name':'附件名称', 'content_type':'内容类型', 'mime_part':'邮件分段标识', 'byte_count':'字节数',
    'schema_version':'结构版本', 'document_id':'文档标识', 'status':'处理状态',
    'pages':'页面', 'page':'页码', 'width':'宽度', 'height':'高度', 'method':'提取方式',
    'coordinate_system':'坐标系', 'warnings':'提示', 'segments':'文本块', 'id':'编号',
    'text':'文字', 'confidence':'置信度', 'bbox':'边界框', 'parameter_candidates':'候选参数',
    'limitations':'适用限制', 'field':'参数名称', 'raw_value':'原始值', 'unit':'单位',
    'raw_text':'原始文字', 'scope':'适用范围', 'issues':'待确认事项', 'source':'来源',
    'segment_id':'文本块编号', 'locator':'定位标识', 'file':'文件',
    'correction':'图像校正', 'enabled':'已启用', 'deskew_degrees_ccw':'逆时针纠偏角度',
    'deskew_evidence':'纠偏依据', 'orientation_degrees_ccw':'逆时针方向校正角度',
    'orientation_requires_review':'方向需复核', 'orientation_scores':'方向评分',
    'angle':'角度', 'score':'评分', 'original_to_corrected_matrix':'原图到校正图变换矩阵',
    'bbox_mapped_to_original':'边界框已映射回原图', 'crop_refinement':'裁剪复识别',
    'original_text':'初次识别文字', 'original_confidence':'初次识别置信度',
    'candidates':'候选结果', 'shape_evidence':'形状依据', 'selection':'选择状态',
    'reference_text_height_pixels':'参考文字高度像素', 'human_verified':'已人工核对',
    'region':'裁剪区域', 'aligned_symbol':'对齐后的符号', 'error_type':'错误类型',
    'line_nearby':'附近有线条', 'decision':'判断', 'stroke_angle_degrees':'笔画角度',
    'elongation':'细长度', 'aspect_ratio':'宽高比', 'enclosed_hole':'存在封闭孔洞',
    'sheet_name':'工作表名称', 'sheet_visibility':'工作表可见性',
    'merged_ranges':'合并单元格范围', 'merged_range_order':'合并范围顺序',
    'cell':'单元格', 'row':'行号', 'column':'列号', 'cell_type':'单元格类型',
    'number_format':'数字显示格式', 'parser':'解析器', 'parser_version':'解析器版本',
    'files':'文件列表', 'skipped_files':'未处理文件', 'source_file':'源文件',
    'format':'文件格式', 'source_unit':'源单位', 'file_attributes':'文件原始属性',
    'graphic_bounds_mm':'图形边界毫米', 'object_counts':'各类图形操作数量',
    'object_count':'图形对象数量', 'diagnostic':'诊断信息', 'code':'诊断代码',
    'message':'说明', 'possible_causes':'可能原因', 'next_action':'建议操作',
    'circular_stroke_widths_mm':'圆形描线宽度分布毫米', 'operations':'操作数量',
    'drill_tools_mm':'钻孔工具分布毫米', 'diameter':'直径', 'operation_type':'操作类型',
    'parser_warnings':'解析器原始警告', 'geometry_file':'几何文件', 'objects':'图形对象',
    'object_id':'对象编号', 'data':'数据', 'type':'类型', 'polarity_dark':'深色极性',
    'attrs':'对象原始属性', 'x':'横坐标', 'y':'纵坐标', 'x1':'起点横坐标',
    'y1':'起点纵坐标', 'x2':'终点横坐标', 'y2':'终点纵坐标',
    'cx':'圆心横坐标', 'cy':'圆心纵坐标', 'clockwise':'顺时针',
    'aperture':'光圈', 'hole_dia':'内孔直径', 'n_vertices':'顶点数量',
    'rotation':'旋转角度', 'plated':'金属化', 'outline':'轮廓点', 'arc_centers':'圆弧中心',
    'macro':'光圈宏', 'parameters':'宏参数', 'primitives':'图元', 'name':'名称',
    'comments':'注释', 'exposure':'曝光', 'length':'长度', 'radius':'半径',
    'r':'半径值', 'w':'宽度值', 'h':'高度值', 'rotation_degrees':'旋转度数',
    'job_id':'任务编号', 'entries':'交接条目', 'note':'交接说明',
    'source_name':'原相对路径', 'source_filename':'原文件名', 'source_sha256':'原文件指纹',
    'processing_status':'处理情况', 'export_status':'打包状态', 'result':'结果路径',
    'result_sha256':'结果文件指纹', 'reason':'原因', 'error':'原始错误信息',
    'expressions':'表达式', 'variable':'变量', 'value':'值', 'number':'序号',
    'vertices':'顶点', 'center_x':'中心横坐标', 'center_y':'中心纵坐标',
    'points':'点列表', 'rotation_deg':'旋转角度度数',
    'original_number':'原始工具编号', 'num_parameters':'宏参数数量', 'coords':'坐标列表',
    'comment':'原始注释', 'x_w':'横向尺寸', 'y_h':'纵向尺寸', 'hole_diameter':'内孔尺寸',
    'shorthand':'单位缩写', 'this_in_mm':'换算为毫米的系数',
    'expr':'表达式内容',
}
VALUES = {
    'text_file_lines':'文本文件行，无图像坐标',
    'mail_text_lines':'邮件正文行，无图像坐标',
    'needs_review':'待复核', 'empty':'未解析到图形对象', 'failed':'失败',
    'partial':'部分完成', 'unsupported':'不支持', 'not_cam_use_document_pipeline':'非图形文件，请使用文档识别流程',
    'ocr':'光学文字识别', 'native':'原生读取', 'gerber':'Gerber图形', 'excellon':'Excellon钻孔',
    'unsupported_archive':'不支持的压缩包', 'unrecognized_cam':'未识别的图形文件',
    'exported':'已打包', 'not_exported':'未打包',
    'Flash':'闪绘', 'Line':'线段', 'Arc':'圆弧', 'Region':'填充区域',
    'CircleAperture':'圆形光圈', 'RectangleAperture':'矩形光圈', 'ObroundAperture':'长圆光圈',
    'PolygonAperture':'多边形光圈', 'ApertureMacroInstance':'光圈宏实例', 'ExcellonTool':'钻孔工具',
    'LengthUnit':'长度单位', 'ApertureMacro':'光圈宏定义',
    'graphic_extent_width':'图形范围宽度', 'graphic_extent_height':'图形范围高度',
    'board_thickness':'板厚', 'layer_count':'层数', 'copper_thickness':'铜厚', 'impedance':'阻抗',
    'page_points_top_left':'页面点坐标，左上角为原点',
    'exif_upright_image_pixels_top_left':'方向信息校正后原图像素坐标，左上角为原点',
    'ocr_input_pixels_top_left':'识别输入图像像素坐标，左上角为原点',
    'worksheet_cells_top_left':'工作表单元格坐标，左上角为原点',
    'applied_crop_candidate':'已采用裁剪复识别候选', 'uncertain':'不确定',
    'possible_slash':'疑似斜杠', 'round_symbol_or_letter':'圆形符号或字母',
    'expanded_symbol':'扩展符号区域', 'cell_line':'单元格文字行', 'context_line':'上下文文字行',
    'insufficient_line_evidence':'线条依据不足', 'inconsistent_line_angles':'线条角度不一致',
    'already_level':'已基本摆正', 'line_angle_estimate':'按线条角度估计',
    'manual_verification_required':'需要人工核对', 'checkboxes_not_interpreted':'未判断勾选框状态',
    'rotated_page_verify_coordinates':'页面存在旋转，请核对坐标',
    'scope_not_assigned':'尚未指定适用范围', 'context_and_tolerance_not_parsed':'未解析上下文和公差',
    'cached_formula_values_not_recalculated':'使用公式缓存值，未重新计算',
    'embedded_images_not_processed':'未处理嵌入图片', 'display_number_format_not_applied':'未应用单元格显示格式',
    'not_board_dimensions':'不是已确认的成品板尺寸',
    'bounds_include_clear_objects_and_aperture_extent':'范围包含清除图形与光圈边界',
    'no_parsed_graphic_objects':'未产出图形对象',
    'row_start,row_end_exclusive,column_start,column_end_exclusive;zero_based':'起始行、结束行（不含）、起始列、结束列（不含）；索引从零开始',
    'No table cell association or cross-page matching':'未关联表格单元格或跨页信息',
    'No inferred scope, tolerances, checkbox state or missing-field conclusions':'未推断适用范围、公差、勾选框状态或字段缺失结论',
    'Candidate JSON is not review_engine input; scope must be assigned first':'候选参数不是审核引擎直接输入，需先指定适用范围',
    'No semantic parameter extraction or table cell association':'未执行语义参数提取或表格单元格关联',
    'Image coordinates are pixels; PDF coordinates are page points':'图片坐标使用像素，PDF坐标使用页面点',
    'Worksheets represented as pages, not printed pages':'以工作表为页，不是打印分页',
    'Cached formula values only; exact formatted display may differ':'仅读取公式缓存值，可能与格式化显示不同',
    'Embedded pictures, macros and controls are not extracted':'未提取嵌入图片、宏和控件',
    'No layer roles inferred from filenames':'不根据文件名推断图层用途',
    'Graphic extent is not verified board size; clear/dark geometry not boolean-composited':'图形范围不是已确认的板尺寸，尚未对深浅色图形做布尔合成',
    'Stroke widths are drawing operations, not minimum finished copper trace widths':'描线宽度来自绘图操作，不是成品铜线最小宽度',
    'Drill operations are not deduplicated physical hole counts; routes are separate operations':'钻孔操作未去重为实际孔数，铣槽单独计为操作',
    'Object coordinates and aperture dimensions retain their individual source units':'对象坐标和光圈尺寸分别保留各自源单位',
    'No board thickness, material, copper thickness, clearance or stackup inference':'不推断板厚、材料、铜厚、间距或层叠',
    'No engineering approval; B must support this schema separately from OCR pages':'未经工程审核，成员B需按此结构单独读取，不能套用OCR页面结构',
    'Nested archives/RAR/7z/tar and external drill settings are not processed':'不处理嵌套压缩包、RAR、7z、tar以及外部钻孔配置',
}
ENUM_FIELDS = {'status','method','field','type','format','operation_type','coordinate_system','selection',
               'decision','region','deskew_evidence','warnings','issues','limitations','export_status',
               'code','merged_range_order'}
# These are original source dictionaries or raw strings, not application field definitions.
OPAQUE = {'file_attrs','file_attributes','attrs','parser_warnings','error','text','raw_text',
          'original_text','raw_value','number_format','source_file','source_name','source_filename',
          'document_id','source_sha256','result_sha256','locator','sheet_name','name','comments','comment'}
REVERSE_KEYS = {v:k for k,v in KEYS.items()}
REVERSE_VALUES = {v:k for k,v in VALUES.items()}
assert len(KEYS) == len(REVERSE_KEYS)
assert len(VALUES) == len(REVERSE_VALUES)


def _convert(value, reverse=False, field=None):
    if field in OPAQUE:
        return value
    keys = REVERSE_KEYS if reverse else KEYS
    enums = REVERSE_VALUES if reverse else VALUES
    if isinstance(value,dict):
        converted={}
        for key,item in value.items():
            original=REVERSE_KEYS.get(key,key) if reverse else key
            target=(enums.get(key,key) if field=='object_counts' else keys.get(key,key))
            if target in converted:
                raise ValueError('结果字段转换发生重名，停止写入')
            converted[target]=_convert(item,reverse,original)
        return converted
    if isinstance(value,(tuple,list)):
        return [_convert(item,reverse,field) for item in value]
    if isinstance(value,str) and field in ENUM_FIELDS:
        return enums.get(value,value)
    return value


def to_chinese(value):
    if not isinstance(value,dict):raise ValueError('结果必须是对象')
    if value.get('字段语言')=='中文':
        return value
    converted=_convert(value)
    return {'字段语言':'中文','字段规范版本':VERSION,**converted}


def to_internal(value):
    if isinstance(value,dict) and value.get('字段语言')=='中文':
        if value.get('字段规范版本') != VERSION:raise ValueError('不支持的中文字段版本')
        return _convert({k:v for k,v in value.items() if k not in {'字段语言','字段规范版本'}},True)
    return value


def dumps_result(value):
    return json.dumps(to_chinese(value),ensure_ascii=False,indent=2,allow_nan=False)+'\n'


def loads_result(text):
    return to_internal(json.loads(text))
