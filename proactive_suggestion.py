import pandas as pd
import os
import json
from openai import OpenAI
import base64
from fuzzywuzzy import fuzz
from sentence_transformers import SentenceTransformer
import numpy as np
import time as timer
import csv
import traceback



client = OpenAI(api_key="XXX",
                base_url="XXX")


model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')


def encode_base64_content_from_file(file_path: str) -> str:
    """Encode a local image file to base64 format."""
    with open(file_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode("utf-8")


def text_similarity(text1, text2):

    # 字符串相似度计算（基于编辑距离）
    edit_score = fuzz.ratio(text1, text2) / 100

    # 语义相似度计算（基于Sentence-BERT）
    embeddings = model.encode([text1, text2])
    semantic_score = np.dot(embeddings[0], embeddings[1]) / (
            np.linalg.norm(embeddings[0]) * np.linalg.norm(embeddings[1])
    )

    return round((edit_score+semantic_score)/2, 2)


def load_user_profile(user_id):
    user_profile_path = 'user_profile.csv'
    df = pd.read_csv(user_profile_path)

    # 查找 user_id 等于指定值的那一行
    row = df[df['user_id'] == int(user_id)]

    # 如果找到匹配的行，返回其余 5 列的值
    if not row.empty:
        result = row.iloc[0, 1:].tolist()
        text = f'{result[0]}，{str(result[1])}岁，职业为{result[2]}，现居{result[3]}，{result[4]}，使用{result[5]}手机'
        return text
    else:
        print("没有找到匹配的 user_id")


def get_previous_intents(user_id, time):
    csv_file = 'total.csv'
    df = pd.read_csv(csv_file)

    # 筛选出 user_id 列等于指定 user_id 的行
    filtered_df = df[df['user_id'] == int(user_id)]

    # 筛选出 time 列小于指定 time 的行
    filtered_df = filtered_df[filtered_df['time'] < str(time)]

    # 随机抽取 20 行，如果符合条件的行不足 20 行，则抽取所有符合条件的行
    filtered_df = filtered_df.sort_values(by='time', ascending=True)
    filtered_df = filtered_df.tail(20)

    result = []
    for _, row in filtered_df.iterrows():
        r_time = row['time']
        r_scenario = row['scenario']
        r_intent = row['intentDescription']
        result.append(f'时间：{r_time}，地点：{r_scenario}，意图：{r_intent}')

    return result


def get_prompt(profile, time, scenario, previous_intents):
    prompt = f"""You are an Android GUI agent. You are given the first few screenshots of the user's action (arranged in chronological order) and some supplementary information. You need to infer the user's intent. 

## Input
User_profile: {profile}
Time: {time}
Scenario: {scenario}
Previous_intents: {previous_intents}

## Note
- Express the user's intent unambiguously in one Chinese sentence, including all necessary information.
- Clearly state the name of the app which the user is using, and the final effect the user wants to achieve.
- Previous_intents contains the user's intents at certain times and in certain scenarios in the past.
- Do not output anything other than the user's intent.

The user's intent:
"""

    return prompt


def llm_client(level, img1, img2, img3, prompt):
    if level == 0:
        try:
            completion = client.chat.completions.create(
                model="deepseek-ai/deepseek-vl2",
                messages=[
                    {"role": "user", "content": [
                        {"type": "text", "text": prompt},
                    ],
                     }
                ],
            )

            return completion.choices[0].message.content.strip(), completion.usage.total_tokens


        except Exception as e:

            # 打印错误信息

            print(f"Error occurred: {e}")

            # 打印详细的错误堆栈信息

            print(traceback.format_exc())

            return 'ERROR', 0

    elif level == 1:
        completion = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "user", "content": [
                    # 第一张图像链接，如果传入本地文件，请将url的值替换为图像的Base64编码格式
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/jpg;base64,{img1}"}, },
                    {"type": "text", "text": prompt},
                ],
                 }
            ],
            stream=False,
            # 解除以下注释会在最后一个chunk返回Token使用量
            # stream_options={
            #     "include_usage": True
            # }
        )

        print(completion.choices[0].message.content)
        return completion.choices[0].message.content

    elif level == 3:
        try:
            completion = client.chat.completions.create(
                model="qwen2.5-vl-7b-instruct",
                messages=[
                    {"role": "user", "content": [
                        {"type": "image_url", "image_url": {
                            "url": f"data:image/jpg;base64,{img1}"}, },
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpg;base64,{img2}"}, },
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpg;base64,{img3}"}, },
                        {"type": "text", "text": prompt},
                    ],
                     }
                ],
            )

            return completion.choices[0].message.content.strip(), completion.usage.total_tokens

        except:
            return 'ERROR', 0


def main(episode_path, result_path):
    # 找截图和意图文件
    for file in os.listdir(episode_path):
        if file.startswith('Screenshots'):
            screenshot_path = os.path.join(episode_path, file)
            break
    survey_json_path = os.path.join(episode_path, "survey_result.json")

    # 获取时间地点，和真实意图
    with open(survey_json_path, 'r', encoding='utf-8') as file:
        data = json.load(file)
    user_id = data['user_id']
    time = data['time']
    scenario = data['scenario']
    intent = data['intentDescription']

    # 获取截图
    jpg_files = []
    for file in os.listdir(screenshot_path):
        if file.endswith(".jpg"):
            jpg_files.append(os.path.join(screenshot_path, file))
    jpg_files.sort()

    img1 = encode_base64_content_from_file(jpg_files[0])
    img2 = encode_base64_content_from_file(jpg_files[1])
    img3 = encode_base64_content_from_file(jpg_files[2])

    user_profile = load_user_profile(user_id)
    previous_intents = str(get_previous_intents(user_id, time))

    prompt = get_prompt(user_profile, time, scenario, previous_intents)

    start_time = timer.time()
    # result, token = llm_client(3, img1, img2, img3, prompt)
    result, token = llm_client(0, img1, img2, img3, prompt)
    end_time = timer.time()
    execution_time = round(end_time - start_time, 2)

    similarity = text_similarity(intent, result)

    print((intent, result, similarity, execution_time, token))

    if os.path.exists(result_path):
        with open(result_path, mode='a', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow([intent, result, similarity, execution_time, token])
    else:
        with open(result_path, mode='w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            # 写入表头
            writer.writerow(['original_intent', 'predicted_intent', 'similarity', 'time', 'token'])
            writer.writerow([intent, result, similarity, execution_time, token])





base_dir = os.path.dirname(os.path.abspath(__file__))
test_path = 'xxx'
result_path = 'xxx'

# 打开 CSV 文件
with open(test_path, mode='r', newline='', encoding='utf-8') as file:
    csv_reader = csv.DictReader(file)  # 使用 DictReader 将每行读为字典

    for row in csv_reader:
        user_id = row['user_id']  # 假设 'user_id' 是列名
        time = row['time']

        episode_path = os.path.join(base_dir, user_id, time)
        main(episode_path, result_path)


















# prompt = f"""You are an Android GUI agent. You are given the first few screenshots of the user's action (arranged in chronological order) and some supplementary information. You need to infer the user's intent.
#
# ## Input
# User_profile: {profile}
# Time: {time}
# Scenario: {scenario}
# Previous_intents: {previous_intents}
#
# ## Output Format
# 1. ...
# 2. ...
# 3. ...
#
# ## Note
# - Express the user's intent unambiguously in one Chinese sentence, including all necessary information.
# - Clearly state the name of the app which the user is using, and the final effect the user wants to achieve.
# - Previous_intents contains the user's intents at certain times and in certain scenarios in the past.
# - You should output the three most likely user intents, and the likelihood of these three should gradually decrease. Do not output anything other than the user's intent.
#
# The user's intent:
# """