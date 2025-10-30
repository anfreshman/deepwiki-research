from jinja2 import Environment, FileSystemLoader

"""


"""

prompts = Environment(loader=FileSystemLoader('backend/prompt/'))

# 单分支wiki目录生成
STRUCT_SINGLE_BRANCH_INFO_PROMPT = prompts.get_template('STRUCT_SINGLE_BRANCH_INFO_PROMPT.j2')

# 章节md文档内容生成
CHAPTER_DETAILS_PROMPT = prompts.get_template('CHAPTER_DETAILS_PROMPT.j2')

