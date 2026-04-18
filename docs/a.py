import os

import requests

url = 'https://api.twitterapi.io/twitter/user/followings?userName=KaitoEasyAPI'
headers = {'x-api-key': os.environ['TWITTERAPI_KEY']}
response = requests.get(url, headers=headers)
print(response.json())
