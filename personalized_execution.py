import pandas as pd
import os
import json
from openai import OpenAI
import base64
from fuzzywuzzy import fuzz
import time as timer
import csv
import re
import xml.etree.ElementTree as ET
import subprocess
from datetime import datetime
import uiautomator2 as u2
from PIL import Image
import traceback
import io


# Change the API call to the LLM (in compliance with the OpenAI format).
client = OpenAI(
    api_key="XXX",
    base_url="XXX",
)

# Change the name of the LLM here.
llm_model = "XXX"

# Change the path of test tasks and the path for saving the results.
base_dir = os.path.dirname(os.path.abspath(__file__))
test_path = 'sampled_test_execution.csv'
result_path = f'result_execution/{llm_model}_execution.csv'

# Change the user profile file path here.
user_profile_path = 'user_profile.csv'

# Change the path of the CSV file that stores all user intents.
csv_file = 'total.csv'

# Change the path where screenshots and XML files are stored during the interaction process with the mobile phone.
interaction_file_path = 'execution_screenshots_xml'

# Change the file path for storing the single-step results here.
single_step_path = 'execution_single_step'


d = u2.connect()


class ADBController:
    def __init__(self, output_dir):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)

    def _execute_adb(self, command):
        try:
            result = subprocess.run(
                command,
                shell=True,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            return result.stdout.strip()
        except subprocess.CalledProcessError as e:
            print(f"命令执行失败: {e}")
            return False

    def _take_screenshot(self, timestamp):
        filename = f"screenshot_{timestamp}.jpg"
        output_path = os.path.join(self.output_dir, filename)

        try:
            screenshot_data = subprocess.check_output(
                ["adb", "exec-out", "screencap", "-p"],
                stderr=subprocess.STDOUT
            )
            image = Image.open(io.BytesIO(screenshot_data))
            if image.mode == 'RGBA':
                image = image.convert('RGB')

            with open(output_path, "wb") as f:
                image.save(f, "JPEG", quality=10)
            return output_path
        except subprocess.CalledProcessError as e:
            print(f"截图失败: {e}")
            return None

    def _get_accessibility_tree(self, timestamp):
        xml = d.dump_hierarchy()
        if not xml:
            print("无法生成无障碍树文件")
            return None

        local_filename = f"accessibility_{timestamp}.xml"
        local_path = os.path.join(self.output_dir, local_filename)
        with open(local_path, "w", encoding="utf-8") as file:
            file.write(xml)

        return local_path

    def _handle_action(self, command_type, **kwargs):
        commands = {
            "click": lambda: self._execute_adb(
                f"adb shell input tap {kwargs['coordinates'][0]} {kwargs['coordinates'][1]}"
            ) is not None,
            "long_click": lambda: self._execute_adb(
                f"adb shell input swipe {kwargs['coordinates'][0]} {kwargs['coordinates'][1]} "
                f"{kwargs['coordinates'][0]} {kwargs['coordinates'][1]} 500"
            ) is not None,
            "type": lambda: d.send_keys(kwargs['content']) or True,
            "scroll": lambda: self._handle_scroll(
                kwargs["coordinates"], kwargs["direction"]
            ),
            "press_home": lambda: self._execute_adb("adb shell input keyevent 3") is not None,
            "press_back": lambda: self._execute_adb("adb shell input keyevent 4") is not None,
            "press_recent": lambda: self._execute_adb("adb shell input keyevent 187") is not None,
            "wait": lambda: timer.sleep(2) or True,
            "open_app": lambda: d.app_start(kwargs['content']) or True,
            "finished": lambda: self._finish_app(),
        }

        if command_type not in commands:
            raise ValueError(f"不支持的命令类型: {command_type}")

        return commands[command_type]()

    def _handle_scroll(self, coordinates, direction):
        distance = 500
        duration = 300

        x, y = coordinates
        direction_map = {
            "down": (x, y - distance),
            "up": (x, y + distance),
            "right": (x - distance, y),
            "left": (x + distance, y)
        }

        if direction not in direction_map:
            raise ValueError(f"无效的滑动方向: {direction}")

        end_x, end_y = direction_map[direction]
        return self._execute_adb(
            f"adb shell input swipe {x} {y} {end_x} {end_y} {duration}"
        ) is not None

    def _finish_app(self):
        d.app_stop_all()

    def execute_command(self, command_type, **kwargs):
        print(f"[执行命令] {command_type} {kwargs}")

        success = self._handle_action(command_type, **kwargs)

        if command_type == "wait":
            pass
        else:
            timer.sleep(1)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

        screenshot_path = self._take_screenshot(timestamp)
        accessibility_path = self._get_accessibility_tree(timestamp)

        return screenshot_path, accessibility_path


def encode_base64_content_from_file(file_path: str) -> str:
    """Encode a local image file to base64 format."""
    with open(file_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode("utf-8")


def text_similarity(text1, text2):

    edit_score = fuzz.ratio(text1, text2) / 100
    return round(edit_score, 2)


def get_actions_text(user_id, time):
    action_path = os.path.join(base_dir, str(user_id), str(time), 'action.jsonl')
    if not os.path.exists(action_path):
        return ''
    result = []

    with open(action_path, 'r', encoding='utf-8') as file:
        for line in file:

            data = json.loads(line.strip())

            for key, value in data.items():
                result.append(str(value))

    big_string = '，'.join(result)
    return big_string


def get_previous_actions(user_id, time, intent):
    df = pd.read_csv(csv_file)

    filtered_df = df[df['user_id'] == int(user_id)]

    filtered_df = filtered_df[filtered_df['time'] < str(time)]

    filtered_df['similarity'] = filtered_df['intentDescription'].apply(lambda x: text_similarity(intent, x))
    max_index = filtered_df['similarity'].idxmax()
    best_match = filtered_df.loc[max_index]

    result = get_actions_text(best_match['user_id'], best_match['time'])

    return result


def get_different_type_actions(user_id, time, intent):

    df = pd.read_csv(csv_file)

    type_1 = [1, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29, 31, 32, 34,
              36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 51, 52, 53, 54, 55, 56, 57, 58, 59,
              61, 62, 63, 64, 65, 66, 67, 69, 71, 72, 76, 83, 90, 91, 99, 100]
    type_2 = [30, 70, 73, 74, 75, 77, 79, 80, 86, 88, 89, 93, 94, 95, 96, 97]

    if int(user_id) in type_1:
        target_df = df[df['user_id'].isin(type_2)]
    if int(user_id) in type_2:
        target_df = df[df['user_id'].isin(type_1)]

    target_df['similarity'] = target_df['intentDescription'].apply(lambda x: text_similarity(intent, x))
    max_index = target_df['similarity'].idxmax()
    best_match = target_df.loc[max_index]

    result = get_actions_text(best_match['user_id'], best_match['time'])

    return result


def extract_nodes_to_csv(xml_file):

    nodes_data = []

    tree = ET.parse(xml_file)
    root = tree.getroot()

    for node in root.iter("node"):

        text = node.get("text", "").strip()
        content_desc = node.get("content_desc", "").strip()
        hint = node.get("hint", "").strip()

        if not any([text, content_desc, hint]):
            continue

        non_empty_values = [value for value in [text, content_desc, hint] if value]

        result = '，'.join(non_empty_values)

        bounds = node.get("bounds", "")
        if not bounds:
            continue

        coords = re.findall(r"\d+", bounds)
        if len(coords) != 4:
            continue

        try:
            x1, y1, x2, y2 = map(int, coords)
            center_x = (x1 + x2) // 2
            center_y = (y1 + y2) // 2
        except ValueError:
            continue

        nodes_data.append((result, (center_x, center_y)))

    return str(nodes_data)


def load_user_profile(user_id):
    df = pd.read_csv(user_profile_path)

    row = df[df['user_id'] == int(user_id)]

    if not row.empty:
        result = row.iloc[0, 1:].tolist()
        text = f'{result[0]}，{str(result[1])}岁，职业为{result[2]}，现居{result[3]}，{result[4]}，使用{result[5]}手机'
        return text
    else:
        print("没有找到匹配的 user_id")


def get_prompt(instruction, profile, size, screen_description, actions_reference, previous_actions):
    prompt = f"""You are an Android GUI agent. You are given an instruction and current screenshot and some supplementary information. You need to perform the next action to complete the instruction. 

## Input
User_instruction: {instruction}
User_profile: {profile}
Screen_width_height: {size}
Screen_description: {screen_description}
Actions_reference: {actions_reference}
Previous_actions: {previous_actions}

## Action Space
click(coordinates=(x,y), content='')
long_click(coordinates=(x,y), content='')
type(text='')
scroll(coordinates=(x,y), direction='down or up or right or left')
press_back()
press_home()
press_recent()
wait()
finished()

## Note
- 'coordinates' should represent the coordinates of the click point. The origin is the upper left corner of the screenshot, with x increasing to the right and y increasing downward.
- 'content' should represent the original text at the click point or the description of the icon, usually in Chinese.
- 'text' should represent all the original text that the user intends to input. (usually in Chinese, and usually included in User_instruction)
- 'press_back()', 'press_home()', 'press_recent()' means that go to previous screen, home screen, recent apps screen, respectively.
- 'wait()' means that wait until the next observation is received. This usually occurs during loading or switching windows.
- 'finished()' means that the instruction is completed. 
- Screen_description contains some correct 'content' and 'coordinates' of the UI, which can be directly referenced.
- Actions_reference represents the complete sequence of actions that the user performed when executing a similar instruction in the past, which can be used for reference.
- Previous_actions contains the sequence of actions you have already performed under the current instruction.
- Only one action in Action Space can be taken. Do not output anything other than the action to take.

The action to take:
"""

    return prompt


def llm_client(img, prompt):
    try:
        completion = client.chat.completions.create(
            model=llm_model,
            messages=[
                {"role": "user", "content": [
                    {"type": "image_url",
                     "image_url": {"url": f"data:image/jpg;base64,{img}"}, },
                    {"type": "text", "text": prompt},
                ],
                 }
            ],
            stream=False,
        )

        return completion.choices[0].message.content.strip(), completion.usage.total_tokens


    except Exception as e:

        print(f"Error occurred: {e}")
        print(traceback.format_exc())

        return 'ERROR', 0


def text_parser(s):
    action_matches = re.findall(
        r'\b(click|long_click|type|scroll|press_back|press_home|press_recent|wait|finished)\b',
        s,
        flags=re.IGNORECASE
    )

    if len(action_matches) != 1:
        return 'wait', {}
    action = action_matches[0].lower()

    simple_actions = ['press_back', 'press_home', 'press_recent', 'wait', 'finished']
    if action in simple_actions:
        return action, {}

    if action in ['click', 'long_click']:
        numbers = re.findall(r'\d+', s)
        if len(numbers) != 2:
            return 'wait', {}
        return action, {"coordinates": (int(numbers[0]), int(numbers[1]))}

    if action == 'scroll':
        numbers = re.findall(r'\d+', s)
        if len(numbers) != 2:
            return 'wait', {}

        dir_matches = re.findall(r'\b(up|down|left|right)\b', s, flags=re.IGNORECASE)
        if len(dir_matches) != 1:
            return 'wait', {}

        return 'scroll', {"coordinates": (int(numbers[0]), int(numbers[1])), "direction": dir_matches[0].lower()}

    if action == 'type':
        content_matches = re.findall(r"text='([^']*)'", s)
        if len(content_matches) != 1:
            return 'wait', {}
        return 'type', {"content": content_matches[0]}

    return 'wait', {}


def main(episode_path, result_path):
    survey_json_path = os.path.join(episode_path, "survey_result.json")
    action_jsonl_path = os.path.join(episode_path, 'action.jsonl')

    with open(survey_json_path, 'r', encoding='utf-8') as file:
        data = json.load(file)
    user_id = data['user_id']
    time = data['time']
    app = data['app']
    intent = data['intentDescription']

    controller = ADBController(output_dir=interaction_file_path)
    screenshot, accessibility = controller.execute_command('open_app', **{"content": app})

    user_profile = load_user_profile(user_id)
    real_action_text = get_actions_text(user_id, time)
    previous_action = get_previous_actions(user_id, time, intent)
    dif_action = get_different_type_actions(user_id, time, intent)
    action_history = ''
    step = 0
    total_time = 0
    total_token = 0
    line_count = 0
    with open(action_jsonl_path, 'r', encoding='utf-8') as file:
        for line in file:
            if line.strip():
                line_count += 1

    result = 'start'
    while result != 'finished()' and step <= 2.5*line_count:

        with Image.open(screenshot) as img:
            size = f"{img.size[0]}x{img.size[1]}"
        img = encode_base64_content_from_file(screenshot)
        screen_des = extract_nodes_to_csv(accessibility)
        prompt = get_prompt(intent, user_profile, size, screen_des, previous_action, action_history)

        start_time = timer.time()
        result, token = llm_client(img, prompt)
        end_time = timer.time()
        total_time += round(end_time - start_time, 2)
        total_token += token
        step+=1
        action_history += f'{result}，'

        print(result)
        temp_path = os.path.join(survey_json_path, f'{llm_model}_{user_id}_{time}.csv')
        if os.path.exists(temp_path):
            with open(temp_path, mode='a', newline='', encoding='utf-8') as file:
                writer = csv.writer(file)
                writer.writerow([screenshot, result])
        else:
            with open(temp_path, mode='w', newline='', encoding='utf-8') as file:
                writer = csv.writer(file)
                writer.writerow(['screen', 'action'])

        action_type, params = text_parser(result)
        screenshot, accessibility = controller.execute_command(action_type, **params)


    similarity = text_similarity(real_action_text, action_history)
    dif_similarity = text_similarity(dif_action, action_history)
    if dif_similarity == 0:
        dif_similarity = 0.4
    final_sim = similarity/dif_similarity
    step_ratio = step/line_count

    print((intent, line_count, step, step_ratio, similarity, dif_similarity, final_sim, total_time, total_token))

    if os.path.exists(result_path):
        with open(result_path, mode='a', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow([0, screenshot, intent, line_count, step, step_ratio, similarity, dif_similarity, final_sim, total_time, total_token])
    else:
        with open(result_path, mode='w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(['success', 'screen', 'intent', 'origin_step', 'real_step', 'step_ratio', 'up_sim', 'down_sim', 'similarity', 'time', 'token'])
            writer.writerow([0, screenshot, intent, line_count, step, step_ratio, similarity, dif_similarity, final_sim, total_time, total_token])



with open(test_path, mode='r', newline='', encoding='utf-8') as file:
    csv_reader = csv.DictReader(file)

    for row in csv_reader:
        user_id = row['user_id']
        time = row['time']

        episode_path = os.path.join(base_dir, user_id, time)
        main(episode_path, result_path)
