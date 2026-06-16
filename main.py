import os
import sys
import json
import asyncio
import smtplib
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import pandas as pd
from apify import Actor
from google.oauth2 import service_account
from googleapiclient.discovery import build

# Helper function to get GSC API client using service account json info
def get_gsc_service(key_dict):
    scopes = ['https://www.googleapis.com/auth/webmasters.readonly']
    credentials = service_account.Credentials.from_service_account_info(
        key_dict, scopes=scopes
    )
    return build('webmasters', 'v3', credentials=credentials)

# Fetch GSC statistics
def fetch_gsc_data(service, site_url, days=30):
    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)
    
    start_date_str = start_date.strftime("%Y-%m-%d")
    end_date_str = end_date.strftime("%Y-%m-%d")
    
    start_row = 0
    row_limit = 25000
    all_rows = []
    
    print(f"Fetching GSC data for {site_url} from {start_date_str} to {end_date_str}...")
    
    while True:
        body = {
            'startDate': start_date_str,
            'endDate': end_date_str,
            'dimensions': ['date', 'query'],
            'rowLimit': row_limit,
            'startRow': start_row
        }
        
        response = service.searchanalytics().query(siteUrl=site_url, body=body).execute()
        rows = response.get('rows', [])
        
        if not rows:
            break
            
        all_rows.extend(rows)
        print(f"Fetched {len(rows)} rows (total: {len(all_rows)})")
        
        if len(rows) < row_limit:
            break
            
        start_row += row_limit
        
    formatted_rows = []
    for r in all_rows:
        keys = r.get('keys', [])
        if len(keys) >= 2:
            formatted_rows.append({
                'date': keys[0],
                'query': keys[1],
                'clicks': r.get('clicks', 0),
                'impressions': r.get('impressions', 0),
                'ctr': r.get('ctr', 0.0),
                'position': r.get('position', 0.0)
            })
            
    return formatted_rows

# Calculate WoW metrics using Pandas
def calculate_wow_data(rows):
    if not rows:
        return pd.DataFrame()
        
    df_raw = pd.DataFrame(rows)
    df_raw['date'] = pd.to_datetime(df_raw['date'])
    
    max_date = df_raw['date'].max()
    
    # Periods definition
    cur_end = max_date
    cur_start = max_date - timedelta(days=6)
    prev_end = max_date - timedelta(days=7)
    prev_start = max_date - timedelta(days=13)
    
    # Split periods
    df_cur = df_raw[(df_raw['date'] >= cur_start) & (df_raw['date'] <= cur_end)]
    df_prev = df_raw[(df_raw['date'] >= prev_start) & (df_raw['date'] <= prev_end)]
    
    # Aggregate current week
    df_cur_agg = df_cur.groupby('query').agg(
        clicks_cur=('clicks', 'sum'),
        imp_cur=('impressions', 'sum'),
        pos_cur=('position', 'mean')
    ).reset_index()
    
    # Aggregate previous week
    df_prev_agg = df_prev.groupby('query').agg(
        clicks_prev=('clicks', 'sum'),
        imp_prev=('impressions', 'sum'),
        pos_prev=('position', 'mean')
    ).reset_index()
    
    # Merge periods
    df = pd.merge(df_cur_agg, df_prev_agg, on='query', how='outer')
    df['clicks_cur'] = df['clicks_cur'].fillna(0).astype(int)
    df['clicks_prev'] = df['clicks_prev'].fillna(0).astype(int)
    df['imp_cur'] = df['imp_cur'].fillna(0).astype(int)
    df['imp_prev'] = df['imp_prev'].fillna(0).astype(int)
    
    # Calculations
    df['clicks_diff'] = df['clicks_cur'] - df['clicks_prev']
    df['imp_diff'] = df['imp_cur'] - df['imp_prev']
    
    # Position difference: positive is improvement
    df['pos_diff'] = df.apply(
        lambda r: round(r['pos_prev'] - r['pos_cur'], 2) if pd.notna(r['pos_prev']) and pd.notna(r['pos_cur']) else None,
        axis=1
    )
    
    df['ctr_cur'] = df.apply(lambda r: round((r['clicks_cur'] / r['imp_cur']) * 100, 2) if r['imp_cur'] > 0 else 0.0, axis=1)
    df['ctr_prev'] = df.apply(lambda r: round((r['clicks_prev'] / r['imp_prev']) * 100, 2) if r['imp_prev'] > 0 else 0.0, axis=1)
    df['ctr_diff'] = round(df['ctr_cur'] - df['ctr_prev'], 2)
    
    df['pos_cur'] = df['pos_cur'].apply(lambda x: round(x, 2) if pd.notna(x) else None)
    df['pos_prev'] = df['pos_prev'].apply(lambda x: round(x, 2) if pd.notna(x) else None)
    
    return df

# Send Email Alert
def send_email_alert(changes, emails, smtp_config, lang='cz'):
    if not emails or not changes:
        return
        
    t = {
        'cz': {
            'subject': "GSC Keyword Alert - triola.cz",
            'title': "Upozornění na změnu pozic klíčových slov",
            'project': "Projekt",
            'date': "Datum kontroly",
            'greeting': "Dobrý den,",
            'intro': "v rámci vašich sledovaných seznamů klíčových slov došlo k významné změně pozice (posun o <strong>3 nebo více míst</strong>):",
            'th_keyword': "Klíčové slovo",
            'th_prev': "Předchozí",
            'th_new': "Nová pozice",
            'th_change': "Změna",
            'footer': "Tento e-mail byl automaticky generován systémem GSC Keyword Tracker."
        },
        'en': {
            'subject': "GSC Keyword Alert - Position Change Detected",
            'title': "GSC Keyword Position Alert",
            'project': "Project",
            'date': "Check Date",
            'greeting': "Hello,",
            'intro': "significant position changes (shift of <strong>3 or more positions</strong>) have been detected in your tracked keywords:",
            'th_keyword': "Keyword",
            'th_prev': "Previous",
            'th_new': "New Position",
            'th_change': "Change",
            'footer': "This email was automatically generated by the GSC Keyword Tracker Actor."
        }
    }
    
    selected_t = t.get(lang, t['cz'])
    
    table_rows = ""
    for c in changes:
        diff = c['pos_diff']
        if diff > 0:
            diff_str = f"+{diff:.1f}"
            color_class = "improvement"
            arrow = "▲"
        else:
            diff_str = f"{diff:.1f}"
            color_class = "decline"
            arrow = "▼"
            
        table_rows += f"""
        <tr>
            <td style="padding: 10px; border-bottom: 1px solid #e2e8f0; font-weight: bold;">{c['query']}</td>
            <td style="padding: 10px; border-bottom: 1px solid #e2e8f0; text-align: center;">{c['pos_prev']:.1f}</td>
            <td style="padding: 10px; border-bottom: 1px solid #e2e8f0; text-align: center; font-weight: bold;">{c['pos_cur']:.1f}</td>
            <td class="{color_class}" style="padding: 10px; border-bottom: 1px solid #e2e8f0; text-align: center; font-weight: bold;">
                {arrow} {diff_str}
            </td>
        </tr>
        """
        
    html_content = f"""
    <html>
    <head>
        <style>
            body {{
                font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;
                color: #2d3748;
                line-height: 1.6;
                background-color: #f7fafc;
                margin: 0;
                padding: 20px;
            }}
            .container {{
                max-width: 600px;
                margin: 0 auto;
                background-color: #ffffff;
                border-radius: 8px;
                box-shadow: 0 4px 6px rgba(0, 0, 0, 0.05);
                padding: 30px;
                border-top: 4px solid #881337;
            }}
            .header {{
                margin-bottom: 25px;
            }}
            .header h1 {{
                font-size: 20px;
                margin: 0 0 10px 0;
                color: #1a202c;
            }}
            .subtitle {{
                font-size: 14px;
                color: #718096;
                margin: 0;
            }}
            table {{
                width: 100%;
                border-collapse: collapse;
                margin: 20px 0;
                font-size: 14px;
            }}
            th {{
                background-color: #f8fafc;
                color: #4a5568;
                font-weight: 600;
                padding: 10px;
                text-align: left;
                border-bottom: 2px solid #e2e8f0;
            }}
            .improvement {{
                color: #16a34a;
            }}
            .decline {{
                color: #dc2626;
            }}
            .footer {{
                margin-top: 30px;
                font-size: 12px;
                color: #a0aec0;
                border-top: 1px solid #e2e8f0;
                padding-top: 15px;
                text-align: center;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>{selected_t['title']}</h1>
                <p class="subtitle">{selected_t['project']}: <strong>triola.cz</strong> | {selected_t['date']}: {datetime.now().strftime("%d.%m.%Y")}</p>
            </div>
            
            <p>{selected_t['greeting']}</p>
            <p>{selected_t['intro']}</p>
            
            <table>
                <thead>
                    <tr>
                        <th>{selected_t['th_keyword']}</th>
                        <th style="text-align: center;">{selected_t['th_prev']}</th>
                        <th style="text-align: center;">{selected_t['th_new']}</th>
                        <th style="text-align: center;">{selected_t['th_change']}</th>
                    </tr>
                </thead>
                <tbody>
                    {table_rows}
                </tbody>
            </table>
            
            <div class="footer">
                {selected_t['footer']}
            </div>
        </div>
    </body>
    </html>
    """
    
    for email in emails:
        print(f"Sending SMTP email notification to {email}...")
        msg = MIMEMultipart('alternative')
        msg['Subject'] = f"{selected_t['subject']} ({datetime.now().strftime('%d.%m.%Y')})"
        msg['From'] = smtp_config['sender']
        msg['To'] = email
        msg.attach(MIMEText(html_content, 'html'))
        
        try:
            server = smtplib.SMTP(smtp_config['server'], smtp_config['port'])
            server.starttls()
            server.login(smtp_config['username'], smtp_config['password'])
            server.sendmail(smtp_config['sender'], email, msg.as_string())
            server.quit()
            print(f"Email sent successfully to {email}")
        except Exception as e:
            print(f"Error sending email to {email}: {e}")

# Run AI Recommendations (OpenAI / Anthropic calls adapted for Actor)
def get_ai_suggestions(df, recommendation_type, provider, api_key, lang='cz'):
    # Select subset of keywords to not exceed tokens limits
    df_active = df.dropna(subset=['pos_cur'])
    if df_active.empty:
        return []
        
    if recommendation_type == 'performance':
        filtered = df_active[(df_active['pos_cur'] >= 6) & (df_active['pos_cur'] <= 25)]
        if filtered.empty:
            filtered = df_active
        filtered = filtered.sort_values(by='imp_cur', ascending=False).head(300)
    elif recommendation_type == 'question':
        question_patterns = r'\b(jak|proč|kde|kdy|co|kdo|jaký|který|kam|odkud|kolik|čím)\b'
        filtered_q = df_active[df_active['query'].str.contains(question_patterns, case=False, na=False, regex=True)]
        if len(filtered_q) < 50:
            filtered = df_active.sort_values(by='imp_cur', ascending=False).head(300)
        else:
            filtered = filtered_q.sort_values(by='imp_cur', ascending=False).head(300)
    else: # cluster
        filtered = df_active.sort_values(by='imp_cur', ascending=False).head(500)
        
    kw_data = []
    for _, row in filtered.iterrows():
        kw_data.append({
            'q': row['query'],
            'clicks': int(row['clicks_cur']),
            'imp': int(row['imp_cur']),
            'pos': round(row['pos_cur'], 1)
        })
        
    system_prompt = (
        "You are an experienced SEO specialist analyzing Google Search Console keywords.\n"
        f"You must respond strictly in JSON format matching the selected language ({lang}). Structure:\n"
        "{\n"
        "  \"recommendations\": [\n"
        "    {\n"
        "      \"list_name\": \"Name of recommended list (in CZ or EN depending on language input)\",\n"
        "      \"reason\": \"Brief strategy reason for this list (in CZ or EN depending on language input)\",\n"
        "      \"keywords\": [\"word1\", \"word2\", ...]\n"
        "    }\n"
        "  ]\n"
        "}"
    )
    
    if recommendation_type == 'cluster':
        user_prompt = f"Categorize/cluster these keywords into logical thematic lists:\n{json.dumps(kw_data, ensure_ascii=False)}"
    elif recommendation_type == 'performance':
        user_prompt = f"Identify low-hanging fruit keywords (positions 8-20 with high impressions), brand terms, and high impressions with low CTR:\n{json.dumps(kw_data, ensure_ascii=False)}"
    else: # question
        user_prompt = f"Identify informational/question-based queries suitable for writing blog posts/FAQ:\n{json.dumps(kw_data, ensure_ascii=False)}"

    try:
        if provider == 'openai':
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            response = client.chat.completions.create(
                model="gpt-4o",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"},
                temperature=0.3
            )
            result_text = response.choices[0].message.content
        elif provider == 'anthropic':
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            response = client.messages.create(
                model="claude-3-5-sonnet-20241022",
                max_tokens=4000,
                system=system_prompt,
                messages=[
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.3
            )
            result_text = response.content[0].text
            
        # Strip markdown if present
        result_text = result_text.strip()
        if result_text.startswith("```"):
            import re
            match = re.search(r'```(?:json)?\s*(.*?)\s*```', result_text, re.DOTALL)
            if match:
                result_text = match.group(1)
                
        return json.loads(result_text).get('recommendations', [])
    except Exception as e:
        print(f"AI Recommender error: {e}")
        return []

# Main Async Actor Entry Point
async def main():
    async with Actor:
        actor_input = await Actor.get_input() or {}
        
        # Read Inputs
        gsc_json_str = actor_input.get('gsc_service_account_json')
        site_url = actor_input.get('gsc_site_url')
        days_to_sync = actor_input.get('days_to_sync', 30)
        tracked_kws = actor_input.get('tracked_keywords', [])
        emails = actor_input.get('recipient_emails', [])
        
        smtp_config = {
            'server': actor_input.get('smtp_server', 'smtp.gmail.com'),
            'port': actor_input.get('smtp_port', 587),
            'username': actor_input.get('smtp_username', ''),
            'password': actor_input.get('smtp_password', ''),
            'sender': actor_input.get('email_sender', '')
        }
        
        openai_key = actor_input.get('openai_api_key', '')
        anthropic_key = actor_input.get('anthropic_api_key', '')
        run_ai = actor_input.get('run_ai_analysis', False)
        ai_type = actor_input.get('ai_analysis_type', 'cluster')
        ai_provider = actor_input.get('ai_provider', 'openai')
        lang = actor_input.get('language', 'cz')
        
        if not gsc_json_str or not site_url:
            print("CRITICAL: Missing GSC service account credentials or site property URL.")
            await Actor.fail(status_message="Missing GSC credentials or property URL in input.")
            return

        # 1. Initialize GSC API
        try:
            key_dict = json.loads(gsc_json_str)
            service = get_gsc_service(key_dict)
        except Exception as e:
            print(f"CRITICAL: Failed to parse GSC service account JSON: {e}")
            await Actor.fail(status_message=f"JSON Parse Error: {e}")
            return
            
        # 2. Fetch data
        try:
            gsc_rows = fetch_gsc_data(service, site_url, days=days_to_sync)
            if not gsc_rows:
                print("WARNING: No data was fetched from Search Console.")
                await Actor.exit(status_message="No rows returned from GSC.")
                return
        except Exception as e:
            print(f"CRITICAL: GSC API Error: {e}")
            await Actor.fail(status_message=f"GSC API Fetch Error: {e}")
            return

        # 3. Calculate WoW statistics
        print("Calculating week-over-week differences...")
        df_wow = calculate_wow_data(gsc_rows)
        if df_wow.empty:
            print("WARNING: WoW calculation returned empty dataset.")
            await Actor.exit(status_message="Empty metrics calculation.")
            return
            
        print(f"Calculated WoW statistics for {len(df_wow)} unique keywords.")
        
        # 4. Check position changes on tracked keywords list
        alerts = []
        if tracked_kws and emails:
            print(f"Checking position changes for {len(tracked_kws)} tracked keywords...")
            df_indexed = df_wow.set_index('query')
            
            for kw in tracked_kws:
                kw = kw.strip()
                if kw in df_indexed.index:
                    row = df_indexed.loc[kw]
                    pos_diff = row['pos_diff']
                    pos_cur = row['pos_cur']
                    pos_prev = row['pos_prev']
                    
                    if pd.notna(pos_diff) and pd.notna(pos_cur) and pd.notna(pos_prev):
                        if pos_diff >= 3.0 or pos_diff <= -3.0:
                            alerts.append({
                                'query': kw,
                                'pos_prev': float(pos_prev),
                                'pos_cur': float(pos_cur),
                                'pos_diff': float(pos_diff)
                            })
                            
            if alerts:
                print(f"Detected {len(alerts)} keywords with position changes of +/- 3.")
                # Send SMTP emails if credentials are provided
                if smtp_config['username'] and smtp_config['password']:
                    send_email_alert(alerts, emails, smtp_config, lang=lang)
                else:
                    print("Skipping SMTP sending: SMTP credentials are not configured in input.")
            else:
                print("No position changes of +/- 3 were detected.")
                
        # 5. Run AI Analysis if enabled
        ai_recommendations = []
        if run_ai:
            ai_key = openai_key if ai_provider == 'openai' else anthropic_key
            if ai_key:
                print(f"Running AI analysis ({ai_provider} - {ai_type})...")
                ai_recommendations = get_ai_suggestions(df_wow, ai_type, ai_provider, ai_key, lang=lang)
                print(f"AI analysis finished. Generated {len(ai_recommendations)} groups.")
            else:
                print("Skipping AI analysis: API Key is missing for the selected provider.")

        # 6. Push data to dataset (Full WoW list + AI recommendations + Alerts metadata)
        print("Pushing data to Apify Dataset...")
        
        # We push all keywords. To make the output extremely useful, we include
        # AI metadata or alert indicators in the record itself.
        ai_groups_map = {}
        for rec in ai_recommendations:
            for kw in rec['keywords']:
                if kw not in ai_groups_map:
                    ai_groups_map[kw] = []
                ai_groups_map[kw].append(rec['list_name'])
                
        alert_map = {a['query']: a['pos_diff'] for a in alerts}
        
        dataset_records = []
        for _, r in df_wow.iterrows():
            kw = r['query']
            rec_dict = {
                'keyword': kw,
                'clicks_this_week': int(r['clicks_cur']),
                'clicks_last_week': int(r['clicks_prev']),
                'clicks_change': int(r['clicks_diff']),
                'impressions_this_week': int(r['imp_cur']),
                'impressions_last_week': int(r['imp_prev']),
                'impressions_change': int(r['imp_diff']),
                'ctr_this_week_pct': float(r['ctr_cur']),
                'ctr_last_week_pct': float(r['ctr_prev']),
                'ctr_change_pct': float(r['ctr_diff']),
                'position_this_week': float(r['pos_cur']) if pd.notna(r['pos_cur']) else None,
                'position_last_week': float(r['pos_prev']) if pd.notna(r['pos_prev']) else None,
                'position_change': float(r['pos_diff']) if pd.notna(r['pos_diff']) else None,
                'is_tracked': (kw in tracked_kws),
                'alert_triggered': (kw in alert_map),
                'ai_clusters': ", ".join(ai_groups_map.get(kw, [])) if kw in ai_groups_map else ""
            }
            dataset_records.append(rec_dict)
            
        # Push records to dataset
        await Actor.push_data(dataset_records)
        
        # Save AI Recommendations to Key-Value Store so users can download it as a standalone JSON file
        if ai_recommendations:
            print("Saving AI recommendations to Key-Value Store...")
            await Actor.set_value('AI_RECOMMENDATIONS', ai_recommendations)
            
        if alerts:
            print("Saving triggered alerts to Key-Value Store...")
            await Actor.set_value('TRIGGERED_ALERTS', alerts)
            
        print("Actor finished successfully!")

if __name__ == "__main__":
    asyncio.run(main())
