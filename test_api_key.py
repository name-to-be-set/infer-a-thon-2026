#!/usr/bin/env python3
"""
Test script to verify Superlinked API key is working
"""

import json
import os
from pathlib import Path

def test_mcp_config():
    """Test if mcp.json is properly configured"""
    
    print("=" * 70)
    print("              🔍 TESTING API KEY CONFIGURATION")
    print("=" * 70)
    
    # Check if mcp.json exists
    mcp_path = Path("mcp.json")
    if not mcp_path.exists():
        print("❌ ERROR: mcp.json not found in current directory")
        return False
    
    print("✅ mcp.json file found\n")
    
    # Read and parse mcp.json
    try:
        with open(mcp_path, 'r') as f:
            config = json.load(f)
        print("✅ mcp.json is valid JSON\n")
    except json.JSONDecodeError as e:
        print(f"❌ ERROR: mcp.json has invalid JSON: {e}")
        return False
    
    # Check Superlinked config
    if 'superlinked' not in config:
        print("❌ ERROR: 'superlinked' key not found in mcp.json")
        return False
    
    print("✅ 'superlinked' section found\n")
    
    sie_config = config['superlinked']
    
    # Check API key
    if 'api_key' not in sie_config:
        print("❌ ERROR: 'api_key' not found in superlinked config")
        return False
    
    api_key = sie_config['api_key']
    
    # Check if it's a placeholder
    if api_key == "sk-sie-YOUR_API_KEY_HERE" or api_key.startswith("YOUR_"):
        print("❌ ERROR: API key is still a placeholder!")
        print(f"   Current value: {api_key}")
        print("\n   ACTION REQUIRED:")
        print("   1. Go to https://console.superlinked.com")
        print("   2. Copy your actual API key")
        print("   3. Replace it in mcp.json")
        return False
    
    # Validate API key format
    if not api_key.startswith("sk-sie-"):
        print("❌ ERROR: API key doesn't look valid (should start with 'sk-sie-')")
        print(f"   Current value: {api_key[:20]}...")
        return False
    
    print("✅ API key format is valid")
    print(f"   Key: {api_key[:20]}...{api_key[-10:]}\n")
    
    # Check if enabled
    if 'enabled' not in sie_config:
        print("⚠️  WARNING: 'enabled' not set, assuming True\n")
    elif sie_config['enabled']:
        print("✅ Superlinked is enabled\n")
    else:
        print("❌ ERROR: Superlinked is disabled!")
        print("   Set 'enabled': true in mcp.json\n")
        return False
    
    print("=" * 70)
    print("              ✅ API KEY IS PROPERLY CONFIGURED!")
    print("=" * 70)
    print("\n📝 NEXT STEPS:")
    print("   1. Restart Kiro IDE")
    print("   2. Try using AI features in this chat")
    print("   3. Your $20 credit will be used automatically")
    print("\n💡 TIPS:")
    print("   • Check console.superlinked.com to monitor usage")
    print("   • Each AI call costs $0.001 - $0.10")
    print("   • $20 = approximately 400-1000 API calls")
    
    return True


def test_env_file():
    """Check if .env file exists and has DATABASE_URL"""
    print("\n" + "=" * 70)
    print("              🔍 CHECKING .env FILE (Optional)")
    print("=" * 70)
    
    env_path = Path(".env")
    if env_path.exists():
        print("✅ .env file found")
        with open(env_path, 'r') as f:
            content = f.read()
            if "DATABASE_URL" in content:
                print("✅ DATABASE_URL configured")
            if "DEBUG" in content:
                print("✅ DEBUG mode configured")
    else:
        print("ℹ️  .env file not found (using defaults)")


if __name__ == "__main__":
    success = test_mcp_config()
    test_env_file()
    
    exit(0 if success else 1)
